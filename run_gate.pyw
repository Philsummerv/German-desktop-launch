"""Launcher used by Task Scheduler (pythonw = no console window)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from german_gate.main import main  # noqa: E402

sys.exit(main())
