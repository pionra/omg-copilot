"""M0 contract tests for fixture test scaffolding."""
from pathlib import Path


def test_parser_placeholder_files_are_present() -> None:
    assert Path("tests/test_golden_cases.py").exists()
    assert Path("tests/test_full_snapshot.py").exists()
