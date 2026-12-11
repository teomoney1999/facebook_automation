"""
Desktop GUI package for Facebook Automation Bot.
"""

from __future__ import annotations

from gui.app import FacebookBotGUI, run_gui
from gui.tk_compat import REPO_DIR, TKINTER_AVAILABLE
from gui.updater import UpdateDialog
from gui.worker import BotWorkerThread, QueueLogHandler

__all__ = [
    "REPO_DIR",
    "TKINTER_AVAILABLE",
    "QueueLogHandler",
    "BotWorkerThread",
    "UpdateDialog",
    "FacebookBotGUI",
    "run_gui",
]
