"""Repeatable lesson prompts and evidence checks for the private Chrome suite."""

import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from scripts.bench_meter import CHAT_HOLD, connect


class Case(NamedTuple):
    language: str
    topic: str
    seconds: int = 30
    pdf: bool = False

    @property
    def boards(self):
        return 2 if self.seconds == 30 else 3


LANGUAGES = {
    "gujarati": Case("gu-IN", "પાણીમાં મૂકેલી પેન્સિલ વાંકી કેમ દેખાય છે?"),
    "kannada": Case("kn-IN", "ಹಗಲಿನಲ್ಲಿ ಆಕಾಶ ನೀಲಿಯಾಗಿ ಏಕೆ ಕಾಣುತ್ತದೆ?"),
    "malayalam": Case("ml-IN", "മഴത്തുള്ളികൾ എങ്ങനെയാണ് രൂപപ്പെടുന്നത്?"),
    "punjabi": Case("pa-IN", "ਰੌਸ਼ਨੀ ਦੇ ਰਾਹ ਵਿੱਚ ਹੱਥ ਰੱਖਣ ਨਾਲ ਪਰਛਾਵਾਂ ਕਿਵੇਂ ਬਣਦਾ ਹੈ?"),
    "odia": Case("od-IN", "ଗଛର ଚେରରୁ ପତ୍ର ପର୍ଯ୍ୟନ୍ତ ପାଣି କିପରି ଯାଏ?"),
}
STREAMING = {
    "neurons": Case("en-IN", "How do neurons communicate across the synaptic gap?", 60),
    "network": Case("en-IN", "Explain neural networks using a simple example.", 60),
    "photosynthesis": Case("hi-IN", "प्रकाश संश्लेषण में पत्तियाँ सूर्य की रोशनी से भोजन कैसे बनाती हैं?", 60),
    "pendulum": Case(
        "en-IN",
        "Compare two pendulums. Explain how changing the length or the bob mass affects the period.",
        60,
        True,
    ),
    "fractions": Case("bn-IN", "অর্ধেক আর চার ভাগের দুই ভাগ কেন সমান? একই আকারের রুটি দিয়ে বোঝাও।"),
    "electricity": Case("ta-IN", "மின்சுற்றில் சுவிட்சை மூடும்போது மட்டும் மின்விளக்கு ஏன் ஒளிர்கிறது?", 60),
}
SUITES = {"languages": LANGUAGES, "streaming": STREAMING}


def pendulum():
    from tests.test_pdf_notes import digital_pdf

    return digital_pdf(
        "For small swings, one period is one full swing out and back to the starting point.",
        "At fixed gravity, quadrupling the string length doubles the small-angle period.",
        "At the same length, changing the bob mass alone leaves the ideal period unchanged.",
    )


def totals(charges):
    return {
        currency: sum(r["amount"] for r in charges if r["currency"] == currency) / 1e6
        for currency in ("INR", "USD")
    }


def requests(ledger, name):
    with connect(ledger) as db:
        return db.execute("SELECT * FROM charges WHERE trial=? ORDER BY id", (name,)).fetchall()


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def assess(folder: Path, case, charges):
    """Cross-check one browser report against its actual worker output and ledger."""
    details = read(folder / "report.json")
    runs = details.get("lessons", [])
    run = runs[0] if len(runs) == 1 else {}
    media = read(folder / "run/render.json")
    mp4 = folder / "run/lesson.mp4"
    digest = None
    if mp4.is_file():
        with mp4.open("rb") as movie:
            digest = hashlib.file_digest(movie, "sha256").hexdigest()
    counts = Counter(r["op"] for r in charges)
    submitted = counts["board"]
    pending = sum(not r["ended"] or not 200 <= r["status"] < 300 for r in charges)
    time = run.get("playingMs")
    complete = run.get("status") == "complete" and bool(run.get("completeMs"))
    waited = run.get("waitsMs", [])
    unmuted = run.get("maxUnmutedPlaying")
    matched = bool(digest and media.get("video_sha256") == digest == run.get("downloadSha256"))
    passed = all(
        (
            complete,
            details.get("passed"),
            details.get("targetSeconds") == case.seconds,
            run.get("submissionStatus") == 202,
            not details.get("errors"),
            run.get("mode") == "fresh",
            run.get("language") == case.language,
            run.get("attempt") == 1,
            run.get("quality") == "high",
            run.get("pace") == "normal",
            run.get("audioDecoded"),
            run.get("muted") is False,
            not run.get("manual"),
            run.get("resets") == 0,
            run.get("maxPlayers") == unmuted == 1,
            run.get("width") == media.get("width") == 1920,
            run.get("height") == media.get("height") == 1080,
            bool(time and 0 < run.get("firstSegmentMs", 0) <= time < run.get("endedMs", 0)),
            bool(run.get("playlistMs") and run.get("firstAudioDecodedMs")),
            matched,
            media.get("channels") == 1,
            len(media.get("scenes", [])) == case.boards,
            not case.pdf or run.get("citedScenes") == case.boards,
            submitted >= case.boards,
            counts["bulbul"] >= case.boards,
            counts["saaras"] >= case.boards,
            counts["lesson_plan"] == 1,
            not pending,
        )
    )
    review = read(folder / "review.json")
    reviewed = bool(
        matched
        and review.get("downloadSha256") == digest
        and review.get("reviewedFullLesson") is True
        and all(
            type(review.get(k)) is int and review[k] >= 0
            for k in ("scientificErrors", "duplicateAudioEvents")
        )
    )
    fields = (
        "language",
        "quality",
        "voice",
        "seconds",
        "notesReadyMs",
        "acceptedMs",
        "runningMs",
        "firstSegmentPublishedMs",
        "firstSegmentMs",
        "playingMs",
        "firstAudioDecodedMs",
        "completeMs",
        "endedMs",
        "runningObservedAfterPlay",
        "width",
        "height",
        "frames",
        "dropped",
        "maxPlayers",
        "maxUnmutedPlaying",
        "resets",
        "waitsMs",
        "openWaitMs",
        "stallsOver250ms",
        "downloadSha256",
        "citedScenes",
    )
    return {
        "targetSeconds": case.seconds,
        "chrome": details.get("browser"),
        "completed": complete,
        "verified": passed,
        "failedStep": details.get("failedStep"),
        "browser": {k: run.get(k) for k in fields},
        "downloadMatchesWorker": matched,
        "plannedBoards": case.boards,
        "requests": dict(counts),
        "postResponseMs": [
            {
                "op": r["op"],
                "status": r["status"],
                "headers": round((r["headers"] - r["started"]) * 1000) if r["headers"] else None,
                "end": round((r["ended"] - r["started"]) * 1000) if r["ended"] else None,
            }
            for r in charges
        ],
        "extraBoardRequests": max(0, submitted - case.boards),
        "directionCorrections": len(
            list((folder / "run/assets").glob("s*/correction/receipt.json"))
        ),
        "incompleteOrRejectedRequests": pending,
        "unreconciledChatHolds": sum(
            r["hold"] == CHAT_HOLD and r["input_tokens"] is None for r in charges
        ),
        "estimatedWithHolds": totals(charges),
        "bufferFree": bool(passed and not waited and run.get("openWaitMs") == 0),
        "scientificErrors": review["scientificErrors"] if reviewed else None,
        "duplicateAudioEvents": review["duplicateAudioEvents"] if reviewed else None,
    }


def summarize(results, expected):
    rows = list(results.values())
    times = [r["browser"]["playingMs"] for r in rows if r["verified"]]
    planned = sum(r["plannedBoards"] for r in rows)
    extra = sum(r["extraBoardRequests"] for r in rows)
    full = len(times) == expected
    return {
        "planned": expected,
        "attempted": len(rows),
        "completed": sum(r["completed"] for r in rows),
        "verified": len(times),
        "reviewed": sum(r["scientificErrors"] is not None for r in rows),
        "progressiveStarts": sum(
            r["verified"] and r["browser"].get("runningObservedAfterPlay") is True for r in rows
        ),
        "medianVerifiedMs": statistics.median(times) if times else None,
        "maxVerifiedMs": max(times, default=None),
        "verifiedUnder20s": sum(t < 20_000 for t in times),
        "allUnder20s": full and max(times) < 20_000,
        "allUnder30s": full and max(times) < 30_000,
        "allBufferFree": full and all(r["bufferFree"] for r in rows),
        "extraBoardRequests": extra,
        "extraPerPlannedBoard": extra / planned if full else None,
        "automatedGoalsMet": full
        and statistics.median(times) < 20_000
        and max(times) < 30_000
        and extra / planned < 0.05
        and all(r["bufferFree"] for r in rows),
        "reviewGoalsMet": full
        and all(r["scientificErrors"] == r["duplicateAudioEvents"] == 0 for r in rows),
    }
