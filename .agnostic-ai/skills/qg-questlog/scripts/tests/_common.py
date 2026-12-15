"""Shared test setup: puts the scripts dir on sys.path, locates fixtures."""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent
FIXTURE = TESTS / "fixtures" / "jei_export_min"
sys.path.insert(0, str(SCRIPTS))

