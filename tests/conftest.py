"""Make the backend package importable for repository-level fixture tests."""
import sys
from pathlib import Path

BACKEND = str(Path(__file__).parents[1] / "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
