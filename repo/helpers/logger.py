"""
Structured Logging and Observability Helper for Facebook Automation Bot.

Provides dual-handler logging (Console + RotatingFileHandler) and automated
screenshot capturing for visual post-mortem debugging.
"""

import logging
from logging.handlers import RotatingFileHandler
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

DEFAULT_LOG_FORMAT = "[%(asctime)s] [%(levelname)-8s] [%(name)s] %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logger(
    name: str = "FacebookBot",
    log_file: Optional[Path] = None,
    level: int = logging.INFO,
    max_bytes: int = 5 * 1024 * 1024,  # 5MB
    backup_count: int = 3
) -> logging.Logger:
    """Configure and return an idempotent logger with Console and RotatingFile handlers."""
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Prevent duplicate handlers on repeated setup
    if logger.handlers:
        return logger

    formatter = logging.Formatter(fmt=DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)

    # 1. Console Handler (stdout)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 2. Rotating File Handler
    if log_file is None:
        base_dir = Path(__file__).resolve().parent.parent
        log_file = base_dir / "logs" / "bot.log"
    else:
        log_file = Path(log_file)

    log_file.parent.mkdir(parents=True, exist_ok=True)

    file_handler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


class _AccountTagFilter(logging.Filter):
    """Prefixes log message once with [account_id] for multi-account observability."""

    def __init__(self, account_id: str):
        super().__init__()
        self.account_id = account_id

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "_account_tagged", False):
            record.msg = f"[{self.account_id}] {record.msg}"
            record._account_tagged = True
        return True


def get_account_logger(
    account_id: str = "default",
    log_file: Optional[Path] = None,
    level: int = logging.INFO,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> logging.Logger:
    """
    Returns an isolated per-account logger with its own RotatingFileHandler.
    Shares a single parent StreamHandler on 'FacebookBot.account' and propagates to root
    (so GUI QueueLogHandler captures records without duplicating file or console output).
    """
    clean_id = (account_id or "default").strip() or "default"
    formatter = logging.Formatter(fmt=DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)

    parent_logger = logging.getLogger("FacebookBot.account")
    parent_logger.setLevel(level)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in parent_logger.handlers):
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        parent_logger.addHandler(console_handler)

    logger = logging.getLogger(f"FacebookBot.account.{clean_id}")
    logger.setLevel(level)
    logger.propagate = True

    if not any(isinstance(flt, _AccountTagFilter) for flt in logger.filters):
        logger.addFilter(_AccountTagFilter(clean_id))

    if log_file is None:
        base_dir = Path(__file__).resolve().parent.parent
        resolved_log = (base_dir / "logs" / "bot.log").resolve()
    else:
        resolved_log = Path(log_file).resolve()

    resolved_log.parent.mkdir(parents=True, exist_ok=True)
    existing_file_handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
    if existing_file_handlers:
        if existing_file_handlers[0].baseFilename == str(resolved_log):
            return logger
        for h in existing_file_handlers:
            h.close()
            logger.removeHandler(h)

    file_handler = RotatingFileHandler(
        filename=str(resolved_log),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def capture_screenshot(
    driver: Any,
    label: str = "error",
    target_dir: Optional[Path] = None
) -> Optional[str]:
    """
    Capture and persist a browser screenshot with timestamped filename.
    
    Returns the absolute path to saved screenshot, or None if failed.
    Guarantees zero unhandled crash if browser is closed or driver is None.
    """
    logger = logging.getLogger("FacebookBot.Screenshot")

    if driver is None:
        logger.warning("Cannot capture screenshot: driver instance is None.")
        return None

    if target_dir is None:
        base_dir = Path(__file__).resolve().parent.parent
        target_dir = base_dir / "logs" / "screenshots"
    else:
        target_dir = Path(target_dir).resolve()

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception as dir_err:
        logger.error(f"Failed to create screenshots directory '{target_dir}': {dir_err}")
        return None

    # Sanitize label for filesystem safety
    safe_label = re.sub(r"[^\w\-_]", "_", label.strip())
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    screenshot_path = target_dir / f"{safe_label}_{timestamp}.png"

    try:
        if hasattr(driver, "save_screenshot"):
            success = driver.save_screenshot(str(screenshot_path))
            if success:
                logger.info(f"📸 Screenshot captured: {screenshot_path}")
                return str(screenshot_path)
            logger.warning(f"save_screenshot returned False for path: {screenshot_path}")
            return None
        elif hasattr(driver, "get_screenshot_as_file"):
            driver.get_screenshot_as_file(str(screenshot_path))
            logger.info(f"📸 Screenshot captured: {screenshot_path}")
            return str(screenshot_path)
        else:
            logger.warning("Driver does not support screenshot methods.")
            return None
    except Exception as exc:
        # Zero silent failure: log warning without crashing caller
        logger.warning(f"Failed to capture screenshot '{label}': {exc}")
        return None
