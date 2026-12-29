"""Release each accepted scene to illustration and narration together."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from copy import deepcopy

from ..run import RunError
from .adapter import freeze_direction
from .core import PlanError
from .director import complete_design, direct
from .review import check_script, correct_script, needs_review


def scenes(client, key, jobs, directory, quality, rate, workers, *, progress=None):
    """Directions can finish out of order. A shared review sees the original full script."""
    by_id = {job["scene_plan"]["id"]: job for job in jobs}
    directions = {}
    pending = {}
    held = set()

    def begin(sid, job, root):
        if progress and not (root / "manifest.json").is_file():
            progress(sid, "designing")
        return direct(client, key, job, root, quality=quality)

    def finish(sid, decision):
        root = directory / sid
        final = complete_design(client, key, by_id[sid], root, deepcopy(decision), quality=quality)
        return freeze_direction(
            by_id[sid], final["scene"], final["design"], root, quality=quality, rate=rate
        )

    def release(sid, decision):
        if not (directory / sid / "manifest.json").exists():
            pending[finalize.submit(finish, sid, decision)] = (sid, "freeze")

    with (
        ThreadPoolExecutor(workers, thread_name_prefix="scene") as pool,
        ThreadPoolExecutor(workers, thread_name_prefix="freeze") as finalize,
    ):
        for sid, job in by_id.items():
            root = directory / sid
            root.mkdir(exist_ok=True)
            if (root / "manifest.json").exists() and not (root / "direction").is_dir():
                raise RunError("Restore the committed direction receipt before continuing.")
            pending[pool.submit(begin, sid, job, root)] = (sid, "direct")
        try:
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda f: pending[f]):
                    sid, op = pending.pop(future)
                    value = future.result()
                    if op == "direct":
                        directions[sid] = value
                        if needs_review(by_id[sid], value):
                            held.add(sid)
                        else:
                            release(sid, value)
                        if len(directions) == len(jobs) and held:
                            ordered = [directions[i] for i in by_id]
                            review = pool.submit(
                                check_script,
                                client,
                                key,
                                jobs,
                                ordered,
                                directory,
                                allow_fallback=True,
                            )
                            pending[review] = ("lesson", "review")
                    elif op == "review":
                        affected = {i["scene_id"] for i in value["issues"]}
                        for index in sorted(held - affected):
                            release(index, directions[index])
                        if affected:
                            repairs = pool.submit(
                                correct_script,
                                client,
                                key,
                                jobs,
                                ordered,
                                directory,
                                value,
                                allow_fallback=True,
                            )
                            pending[repairs] = ("lesson", "correct_script")
                    elif op == "correct_script":
                        for index, revised in zip(by_id, value, strict=True):
                            if index in affected:
                                release(index, revised)
                    else:
                        yield sid, *value
        except (RunError, PlanError) as exc:
            raise RunError(f"{sid} {op}. {exc}") from None
        finally:
            for queued in pending:
                queued.cancel()
