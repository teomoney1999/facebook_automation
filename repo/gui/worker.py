"""
Background worker thread and thread-safe queue logging handler for Desktop GUI.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import queue
import threading
import time
from typing import Any, Dict, List, Optional

from gui.tk_compat import REPO_DIR  # noqa: F401 - ensures REPO_DIR is in sys.path
from config import BotConfig
from facebookbot import FacebookBot
from helpers.common_helpers import format_duration
from services.account_status import inspect_account_status


class QueueLogHandler(logging.Handler):
    """Custom logging handler routing log records into a thread-safe FIFO queue."""

    def __init__(self, log_queue: queue.Queue):
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record: logging.LogRecord):
        try:
            msg = self.format(record)
            self.log_queue.put((record.levelname, msg))
        except Exception:
            self.handleError(record)


class BotWorkerThread(threading.Thread):
    """
    Dedicated worker thread executing the Selenium bot orchestration.
    Prevents UI freeze and handles graceful interrupt signals.
    """

    def __init__(
        self,
        config: BotConfig,
        dry_run: bool = False,
        custom_batch_size: Optional[int] = None,
        check_dom: bool = False,
        check_account_status: bool = False,
        join_mode: bool = False,
        stop_event: Optional[threading.Event] = None,
        event_callback: Optional[Any] = None,
        completion_callback: Optional[Any] = None,
        logger: Optional[logging.Logger] = None,
        images: Optional[List[str]] = None,
        target_links: Optional[List[str]] = None,
        post_content: Optional[str] = None,
        posting_tasks: Optional[Any] = None,
        join_delay_min: Optional[float] = None,
        join_delay_max: Optional[float] = None,
        headless: Optional[bool] = None,
        pause_event: Optional[threading.Event] = None,
    ):
        acc_id = getattr(config, "account_id", "default")
        super().__init__(name=f"BotWorkerThread-{acc_id}", daemon=True)
        self.config = config
        self.dry_run = dry_run
        self.custom_batch_size = custom_batch_size
        self.check_dom = check_dom
        self.check_account_status = check_account_status
        self.join_mode = join_mode
        self.images = images
        self.target_links = target_links
        self.post_content = post_content
        self.posting_tasks = posting_tasks
        self.join_delay_min = join_delay_min
        self.join_delay_max = join_delay_max
        self.headless = headless
        self.stop_event = stop_event or threading.Event()
        self.pause_event = pause_event
        self.event_callback = event_callback
        self.completion_callback = completion_callback
        self.logger = logger or logging.getLogger("WorkerThread")
        self.start_time: float = 0.0
        self.duration_sec: float = 0.0
        self.duration_str: str = "—"

    def run(self):
        self.start_time = time.time()
        self.logger.info("⚡ Worker Thread bắt đầu thực thi tác vụ...")
        results = []
        replace_dict = {}
        if self.headless is not None:
            replace_dict["headless"] = self.headless
            if self.headless and getattr(self.config, "headless_mode", "new") == "new" and not os.environ.get("HEADLESS_MODE"):
                replace_dict["headless_mode"] = "offscreen"
        effective_config = (
            dataclasses.replace(self.config, **replace_dict)
            if (replace_dict and dataclasses.is_dataclass(self.config))
            else self.config
        )
        try:
            if self.check_account_status:
                report = inspect_account_status(effective_config, self.logger, stop_event=self.stop_event)
                summary = report.format_summary()
                for line in summary.splitlines():
                    if line.strip():
                        self.logger.info(line)
                results = [
                    {
                        "status": "ACCOUNT_STATUS",
                        "account_state": report.overall_state.value,
                        "timeframe_hint": report.timeframe_hint,
                        "details": summary,
                    }
                ]
            elif self.check_dom:
                from main import run_dom_check
                code = run_dom_check(effective_config, self.logger, stop_event=self.stop_event)
                results = [{"status": "CHECK_DOM", "details": f"Exit code: {code}"}]
            elif self.join_mode:
                bot = FacebookBot(
                    config=effective_config,
                    target_links=self.target_links,
                    custom_logger=self.logger,
                )
                effective_min = self.join_delay_min if self.join_delay_min is not None else getattr(effective_config, "join_delay_min", 15.0)
                effective_max = self.join_delay_max if self.join_delay_max is not None else getattr(effective_config, "join_delay_max", 35.0)
                effective_limit = self.custom_batch_size or getattr(effective_config, "join_limit", 10)
                join_kwargs: Dict[str, Any] = {
                    "target_links": self.target_links,
                    "dry_run": self.dry_run,
                    "join_limit": effective_limit,
                    "delay_min": effective_min,
                    "delay_max": effective_max,
                    "stop_event": self.stop_event,
                    "event_callback": self.event_callback,
                }
                if self.pause_event is not None:
                    join_kwargs["pause_event"] = self.pause_event
                results = bot.join_groups(**join_kwargs)
            else:
                bot_kwargs: Dict[str, Any] = {
                    "config": effective_config,
                    "target_links": self.target_links,
                    "images": self.images,
                    "custom_logger": self.logger,
                }
                if self.post_content is not None:
                    bot_kwargs["post_content"] = self.post_content
                bot = FacebookBot(**bot_kwargs)

                run_kwargs: Dict[str, Any] = {
                    "dry_run": self.dry_run,
                    "custom_batch_size": self.custom_batch_size,
                    "stop_event": self.stop_event,
                    "event_callback": self.event_callback,
                }
                if self.posting_tasks is not None:
                    bot.target_links = [t.group_url for t in self.posting_tasks]
                    run_kwargs["posting_tasks"] = self.posting_tasks
                if self.pause_event is not None:
                    run_kwargs["pause_event"] = self.pause_event
                results = bot.run(**run_kwargs)
        except Exception as err:
            self.logger.critical("🚨 Lỗi ngoại lệ trong Worker Thread: %s", err, exc_info=True)
            results = [{"status": "CRITICAL_ERROR", "details": str(err)}]
        finally:
            end_time = time.time()
            self.duration_sec = max(0.0, end_time - self.start_time) if self.start_time > 0 else 0.0
            self.duration_str = format_duration(self.duration_sec)
            self.logger.info("⚡ Worker Thread đã hoàn thành trong %s.", self.duration_str)
            if self.completion_callback:
                self.completion_callback(results)
