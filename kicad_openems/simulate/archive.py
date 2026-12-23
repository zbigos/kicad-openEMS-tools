"""Zip a finished run and move it somewhere safe, such as a network drive."""
import json
import shutil
import zipfile
from pathlib import Path

from ..config import Archive


def send(run_dir: Path, settings: Archive) -> Path | None:
    """Pack a run and move it to the archive. Returns the zip, or None if there is nothing to do."""
    if not settings.dir or is_sent(run_dir):
        return None
    info = json.loads((run_dir / "run.json").read_text())
    name = "__".join((info["group"], info["scenario"], info["driver"])) + ".zip"
    packed = run_dir / f".{name}"
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        for path in _contents(run_dir):
            z.write(path, f"{packed.stem[1:]}/{path.relative_to(run_dir)}")
    target = Path(settings.dir).expanduser() / name
    target.parent.mkdir(parents=True, exist_ok=True)
    # Copy under another name first, so that a zip in the archive is always complete.
    arriving = target.with_suffix(".zip.part")
    shutil.copyfile(packed, arriving)
    arriving.replace(target)
    packed.unlink()
    (run_dir / "archived").write_text(f"{target}\n")
    if settings.remove_local:
        for path in _contents(run_dir):
            if path.name != "run.json":            # stays, so that the run still counts as done
                path.unlink()
    return target


def is_sent(run_dir: Path) -> bool:
    return (run_dir / "archived").is_file()


def _contents(run_dir: Path) -> list[Path]:
    return sorted(p for p in run_dir.rglob("*") if p.is_file() and p.name != "archived" and not p.name.startswith("."))
