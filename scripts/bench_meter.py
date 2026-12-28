"""Private Chrome benchmark's spend ledger. Only activated in a dedicated worker."""

import contextlib
import gzip
import json
import os
import re
import sqlite3
import time
import zlib
from pathlib import Path

import httpx

from chalk.alignment import SAMPLE_RATE
from chalk.paid import STT, TTS
from chalk.pruna import ENDPOINT as PRUNA
from chalk.sarvam import ENDPOINT as SARVAM

# Millionths of the respective currency. PAYG pricing and bounds in BENCHMARK.md.
CHAT_HOLD = 131072 * 25
BOARD_COST = 14_000


@contextlib.contextmanager
def connect(ledger):
    with contextlib.closing(sqlite3.connect(ledger, timeout=15)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def initialize(ledger: Path, usd: int, inr: int):
    if min(usd, inr) < 1:
        raise ValueError("Both budgets must be positive.")
    with connect(ledger) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS budget(currency TEXT PRIMARY KEY, cap INTEGER)")
        db.execute("""CREATE TABLE IF NOT EXISTS charges(
            id INTEGER PRIMARY KEY, trial TEXT, currency TEXT, op TEXT, hold INTEGER,
            amount INTEGER, started REAL, headers REAL, status INTEGER, ended REAL,
            input_tokens INTEGER, output_tokens INTEGER)""")
        for key, amount in {"USD": usd, "INR": inr}.items():
            db.execute("INSERT OR IGNORE INTO budget VALUES(?,?)", (key, amount))
            if (
                db.execute("SELECT cap FROM budget WHERE currency=?", (key,)).fetchone()[0]
                != amount
            ):
                raise ValueError("Budget changed. This campaign must retain its original caps.")


def quote(request):
    """Allow only the paid operations needed by these fixed cases."""
    if request.method != "POST":
        raise ValueError("Unexpected paid operation.")
    if request.url == STT:
        # Upper bound including multipart headers. Studio sends mono PCM16 at 24 kHz.
        seconds = (int(request.headers["content-length"]) + SAMPLE_RATE * 2 - 1) // (
            SAMPLE_RATE * 2
        )
        if 1 <= seconds <= 32:
            return "INR", "saaras", (seconds * 490000 + 59) // 60
        raise ValueError("Unpriced audio upload.")
    data = json.loads(request.content)
    if request.url == PRUNA and request.headers.get("model") == "p-image-2":
        image = data["input"]
        if (
            image["width"],
            image["height"],
            image["mode"],
            image["aspect_ratio"],
            image["prompt_upsampling"],
            image["output_format"],
        ) == (1536, 864, "quality", "custom", True, "png"):
            return "USD", "board", BOARD_COST
    if request.url == SARVAM and data["model"] == "sarvam-105b" and data.get("n", 1) == 1:
        name = data.get("response_format", {}).get("json_schema", {}).get("name", "chat")
        if re.fullmatch(r"[a-z_0-9]{1,50}", name):
            return "INR", name, CHAT_HOLD
    if request.url == TTS and data["model"] == "bulbul:v4-flash" and data["text"]:
        return "INR", "bulbul", len(data["text"].encode("utf-16-le")) * 1000
    raise ValueError("Unpriced provider request.")


def reserve(ledger, trial, currency, op, hold):
    with connect(ledger) as db:
        db.execute("BEGIN IMMEDIATE")
        remaining = db.execute(
            """SELECT cap - coalesce(sum(amount),0)
                FROM budget LEFT JOIN charges USING(currency)
                WHERE currency=? GROUP BY currency""",
            (currency,),
        ).fetchone()
        if not remaining or not 0 < hold <= remaining[0]:
            raise RuntimeError("Benchmark spend cap reached.")
        return db.execute(
            "INSERT INTO charges(trial,currency,op,hold,amount,started) VALUES(?,?,?,?,?,?)",
            (trial, currency, op, hold, hold, time.time()),
        ).lastrowid


def usage(raw, encoding):
    """A partial, malformed or missing final usage record keeps the full reservation."""
    try:
        if encoding == "gzip":
            raw = gzip.decompress(raw)
        if raw.lstrip().startswith(b"{"):
            tokens = json.loads(raw)["usage"]
        else:
            tokens = next(
                obj["usage"]
                for line in reversed(raw.splitlines())
                if line.startswith(b"data:")
                and b'"usage"' in line
                and (obj := json.loads(line[5:])).get("usage")
            )
        a, b = tokens["prompt_tokens"], tokens["completion_tokens"]
        if type(a) is int and type(b) is int and a > 0 and b >= 0 and a + b <= 131072:
            return a, b
    except (
        StopIteration,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OSError,
        EOFError,
        zlib.error,
    ):
        pass
    return None


def metered(send, ledger, trial):
    """Wrap streaming transport for this worker only. No extra provider requests."""

    def measured(transport, request):
        if request.url.host == "127.0.0.1" and request.url.port in (3290, 3291):
            return send(transport, request)
        if request.method == "GET":  # Pruna status and board downloads
            return send(transport, request)
        currency, op, hold = quote(request)
        row = reserve(ledger, trial, currency, op, hold)
        response = send(transport, request)
        received = time.time()
        with connect(ledger) as db:
            db.execute(
                "UPDATE charges SET headers=?,status=? WHERE id=?",
                (received, response.status_code, row),
            )
        source = response.stream

        class Body(httpx.SyncByteStream):
            def __iter__(self):
                raw = bytearray()
                for chunk in source:
                    if request.url == SARVAM and raw is not None:
                        raw.extend(chunk)
                        if len(raw) > 2_000_000:
                            raw = None
                    yield chunk
                # A dropped socket or a consumer stopping early leaves the hold in place.
                paid, incoming, outgoing = hold, None, None
                if response.is_success and raw:
                    verified = usage(raw, response.headers.get("content-encoding"))
                    if verified:
                        incoming, outgoing = verified
                        paid = 10 * incoming + 25 * outgoing
                with connect(ledger) as db:
                    db.execute(
                        """UPDATE charges SET ended=?,amount=?,input_tokens=?,
                               output_tokens=? WHERE id=?""",
                        (time.time(), paid, incoming, outgoing, row),
                    )

            def close(self):
                source.close()

        response.stream = Body()
        return response

    return measured


if __name__ == "__main__":
    # No runtime patch to the application or other Python processes.
    from chalk.control import settings
    from chalk.worker import main

    ledger = Path(os.environ["BENCH_LEDGER"])
    env = settings()
    if (
        not ledger.is_file()
        or env.get("CHALK_CONVEX_SITE") != "http://127.0.0.1:3291"
        or env.get("CHALK_CONVEX_URL") != "http://127.0.0.1:3290"
    ):
        raise SystemExit("This worker requires the benchmark ledger and isolated local control.")

    async def no_async(*args, **kwargs):
        raise RuntimeError("No asynchronous provider requests are priced for this suite.")

    httpx.AsyncHTTPTransport.handle_async_request = no_async
    httpx.HTTPTransport.handle_request = metered(
        httpx.HTTPTransport.handle_request, ledger, os.environ["BENCH_TRIAL"]
    )
    raise SystemExit(main())
