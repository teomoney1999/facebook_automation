"""
Facebook Automation Bot - Desktop Graphical User Interface (GUI).

Thin entrypoint & backward-compatible re-export facade for the `gui` package.
"""

from __future__ import annotations

from pathlib import Path
import sys

# Ensure repo directory is in sys.path before importing gui package
REPO_DIR = Path(__file__).resolve().parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from gui import (  # noqa: E402
    TKINTER_AVAILABLE,
    BotWorkerThread,
    FacebookBotGUI,
    QueueLogHandler,
    UpdateDialog,
    run_gui,
)

__all__ = [
    "REPO_DIR",
    "TKINTER_AVAILABLE",
    "QueueLogHandler",
    "BotWorkerThread",
    "UpdateDialog",
    "FacebookBotGUI",
    "run_gui",
]

if __name__ == "__main__":
    run_gui()
