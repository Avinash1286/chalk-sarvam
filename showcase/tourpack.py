"""Add only reviewed recordings of the public gallery to a static gallery build."""

from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOURS = {
    "Chalk-AI-Guided-Tour.mp4": "d35273397a075640993e4b7b7d75bc1bf4cbd7a75e89547b988bd4c2c19335f2",
    "Chalk-AI-Trace-the-Signal.mp4": "15f965d9670ccadc9acf773235cba06361c42d9a4e187703c652bf943b607403",
    "Chalk-AI-Calcium.mp4": "843ebd7450eb978e7fc2a069acb8201e3ed1a4d77fa8dc724215861275450c8e",
}


def publish_tours(source: Path, site: Path) -> None:
    if not (site / "media/catalog.json").is_file():
        raise ValueError("Build the public gallery first.")
    reviewed = {}
    for name, expected in TOURS.items():
        content = (source / name).read_bytes()
        if sha256(content).hexdigest() != expected:
            raise ValueError("Unreviewed movie. No recordings copied.")
        reviewed[name] = content
    folder = site / "demo"
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or any(file.name not in TOURS for file in folder.iterdir()):
        raise ValueError("Unexpected demo directory. Rebuild the gallery.")
    for name, content in reviewed.items():
        path = folder / name
        if path.is_symlink():
            raise ValueError("Expected regular media files.")
        path.write_bytes(content)


if __name__ == "__main__":
    publish_tours(HERE.parent / "outputs/jury28", HERE / "gallery-dist")
    print("Verified and packaged three public walkthroughs.")
