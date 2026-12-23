"""The hard limit on the length of Python files. CI runs this as a check of its own."""
from pathlib import Path

LIMIT = 350                          # lines, tests and examples included. Split a longer file by subject
ROOT = Path(__file__).resolve().parents[1]
NOT_OURS = {"venv", "env", "build", "dist", "node_modules", "work"}


def test_no_python_file_is_too_long():
    files = {path.relative_to(ROOT): len(path.read_text(encoding="utf-8").splitlines()) for path in ROOT.rglob("*.py")
             if not any(part.startswith(".") or part in NOT_OURS for part in path.relative_to(ROOT).parts)}
    assert files
    too_long = [f"{path}: {lines} lines" for path, lines in sorted(files.items()) if lines > LIMIT]
    assert not too_long, f"over {LIMIT} lines: {', '.join(too_long)}"
