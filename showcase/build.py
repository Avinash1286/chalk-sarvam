"""Build the read-only public demo. Only the reviewed clip can enter the site."""

import hashlib
from pathlib import Path

import av

HERE = Path(__file__).resolve().parent
CLIP = HERE.parent / "outputs" / "checkpoint" / "Chalk-AI-Sarvam-Demo.mp4"
SHA256 = "b29ac772f34da06263775ea71b96b054bb8f69f45093e66d47bd1fe86ac10dd4"
STATIC = {"index.html", "style.css", "player.js", "captions.vtt", "favicon.svg"}
PUBLIC = STATIC | {"lesson.mp4", "poster.jpg"}


def reviewed_clip() -> bytes:
    if not CLIP.is_file():
        raise SystemExit("Download the public demo first. See showcase/README.md.")
    video = CLIP.read_bytes()
    if hashlib.sha256(video).hexdigest() != SHA256:
        raise SystemExit("The clip differs from the reviewed 15-second demo.")
    return video


def build():
    video = reviewed_clip()
    out = HERE / "dist"
    out.mkdir(exist_ok=True)
    if out.resolve() != out or any(
        p.name not in PUBLIC or p.is_symlink() or not p.is_file() for p in out.iterdir()
    ):
        raise SystemExit("Expected a dedicated showcase/dist with only public files.")
    for name in STATIC:
        (out / name).write_bytes((HERE / name).read_bytes())
    (out / "lesson.mp4").write_bytes(video)
    with av.open(str(out / "lesson.mp4")) as movie:
        # The completed scattering diagram precedes the recorded player controls.
        frame = next(f for f in movie.decode(video=0) if f.time >= 13)
        frame.to_image().save(out / "poster.jpg", quality=92, subsampling=0, optimize=True)
    print(f"Built {len(PUBLIC)} public files in showcase/dist.")


if __name__ == "__main__":
    build()
