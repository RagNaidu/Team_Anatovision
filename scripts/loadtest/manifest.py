"""SHA-256 manifest of the repository's data/ folder, to prove a load-test session did not touch it.

    .venv/bin/python -m scripts.loadtest.manifest write /tmp/before.txt
    .venv/bin/python -m scripts.loadtest.manifest compare /tmp/before.txt     # exit 0 and "IDENTICAL" when data/ is exactly as it was
"""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def manifest(folder=None):
    folder = Path(folder or ROOT / "data")
    rows = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not p.is_symlink():
            h = hashlib.sha256()
            with p.open("rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            rows.append(f"{h.hexdigest()}  ./{p.relative_to(folder)}")
    return rows


def main(argv):
    cmd, path = argv[0], Path(argv[1])
    if cmd == "write":
        rows = manifest()
        path.write_text("\n".join(rows) + "\n")
        print(f"{len(rows)} files -> {path}")
        return 0
    old = set(path.read_text().splitlines())
    new = set(manifest())
    if old == new:
        print(f"IDENTICAL ({len(new)} files)")
        return 0
    for line in sorted(old - new)[:20]:
        print("changed or removed:", line)
    for line in sorted(new - old)[:20]:
        print("new or changed:", line)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
