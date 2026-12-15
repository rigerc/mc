"""Shared test setup: puts the scripts dir on sys.path, locates fixtures.

    python3 -B -I -m unittest discover -s <skill>/scripts/tests -v
"""
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import zipfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent
# hand-written JEI export fixture (same file as in qg-questlog; kept in sync by the repo's shared-code tool)
FIXTURE = TESTS / "fixtures" / "jei_export_min"
sys.path.insert(0, str(SCRIPTS))


def write_jar(path, files):
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content if isinstance(content, str) else json.dumps(content))
    return path


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path
