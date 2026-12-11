"""
Shared Tkinter compatibility guard and repository path setup for GUI modules.
"""

from __future__ import annotations

from pathlib import Path
import sys

# Ensure repo directory (parent of repo/gui/) is in sys.path
REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText
    TKINTER_AVAILABLE = True
except (ImportError, ModuleNotFoundError):
    tk = None
    filedialog = None
    messagebox = None
    ttk = None
    ScrolledText = None
    TKINTER_AVAILABLE = False

__all__ = [
    "REPO_DIR",
    "TKINTER_AVAILABLE",
    "tk",
    "filedialog",
    "messagebox",
    "ttk",
    "ScrolledText",
]
