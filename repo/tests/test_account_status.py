"""Unit tests for read-only Facebook Account Status & Support Inbox inspection."""

import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from app_ui import BotWorkerThread, FacebookBotGUI
from config import BotConfig
from main import parse_arguments, run_account_status_check
from services.account_status import (
    AccountRestrictionState,
    AccountStatusReport,
    PageCheckResult,
    inspect_account_pages,
    parse_account_status_text,
)
from services.job_dispatcher import JobDispatcher


class TestAccountStatusParser(unittest.TestCase):
    """Tests multilingual text parsing and timeframe extraction."""

    def test_parses_english_restriction_with_expiry(self):
        raw = (
            "Account Status\n"
            "Your account is restricted\n"
            "You can't post in groups until December 4, 2026."
        )
        res = parse_account_status_text(raw, source="Account Status", url="https://www.facebook.com/account_status/")
        self.assertEqual(res.state, AccountRestrictionState.RESTRICTED)
        self.assertEqual(res.timeframe_hint, "until December 4, 2026")

    def test_parses_vietnamese_restriction_with_duration(self):
        raw = "Trạng thái tài khoản\nTài khoản của bạn đang bị hạn chế đăng bài trong 48 giờ."
        res = parse_account_status_text(raw, source="Account Status")
        self.assertEqual(res.state, AccountRestrictionState.RESTRICTED)
        self.assertEqual(res.timeframe_hint, "48 giờ")

    def test_parses_healthy_account_when_no_restrictions(self):
        raw = "Account Status\nNo restrictions\nYour account has no restrictions."
        res = parse_account_status_text(raw, source="Account Status")
        self.assertEqual(res.state, AccountRestrictionState.HEALTHY)
        self.assertIsNone(res.timeframe_hint)

        vn_res = parse_account_status_text("Trạng thái tài khoản\nTài khoản không bị hạn chế.", source="Account Status")
        self.assertEqual(vn_res.state, AccountRestrictionState.HEALTHY)

    def test_mixed_healthy_and_restricted_phrases_stays_restricted(self):
        raw = "No restrictions on ads.\nYour account is restricted from posting in groups for 2 days."
        res = parse_account_status_text(raw, source="Account Status")
        self.assertEqual(res.state, AccountRestrictionState.RESTRICTED)
        self.assertEqual(res.timeframe_hint, "2 days")

    def test_detects_login_redirect_and_unavailable_page(self):
        login_res = parse_account_status_text("", url="https://www.facebook.com/login.php")
        self.assertEqual(login_res.state, AccountRestrictionState.NEEDS_LOGIN)

        unavail_res = parse_account_status_text("This page isn't available right now.")
        self.assertEqual(unavail_res.state, AccountRestrictionState.UNAVAILABLE)


class TestAccountStatusInspection(unittest.TestCase):
    """Tests page navigation, fallback URL handling, CLI, and GUI job dispatch."""

    def test_inspect_account_pages_uses_fallback_and_captures_screenshots(self):
        pages = {
            "https://www.facebook.com/account_status/": "This page isn't available",
            "https://accountscenter.facebook.com/account_status/": (
                "Account Status\nYou can't post or comment for 3 days."
            ),
            "https://www.facebook.com/support/": "Support Inbox\nNo violations to show",
        }
        state = {"url": ""}

        driver = MagicMock()

        def fake_get(url):
            state["url"] = url
            driver.current_url = url

        driver.get.side_effect = fake_get
        body_mock = MagicMock()
        type(body_mock).text = property(lambda self: pages.get(state["url"], ""))
        driver.find_element.return_value = body_mock
        driver.save_screenshot.side_effect = lambda path: Path(path).write_bytes(b"png") or True

        with tempfile.TemporaryDirectory() as tmp:
            report = inspect_account_pages(
                driver,
                logger=logging.getLogger("test_account_status"),
                screenshot_dir=Path(tmp),
                wait_seconds=0.0,
            )

            self.assertEqual(report.overall_state, AccountRestrictionState.RESTRICTED)
            self.assertEqual(report.timeframe_hint, "3 days")
            self.assertEqual(len(report.pages), 2)
            self.assertTrue(all(p.screenshot_path and Path(p.screenshot_path).exists() for p in report.pages))

    def test_cli_flag_and_exit_code_mapping(self):
        with patch("sys.argv", ["main.py", "--check-account-status"]):
            args = parse_arguments()
            self.assertTrue(args.check_account_status)

        cfg = MagicMock(spec=BotConfig)
        mock_report = AccountStatusReport(
            overall_state=AccountRestrictionState.RESTRICTED,
            timeframe_hint="24 giờ",
            pages=[
                PageCheckResult(
                    source="Account Status",
                    url="https://www.facebook.com/account_status/",
                    state=AccountRestrictionState.RESTRICTED,
                    timeframe_hint="24 giờ",
                )
            ],
        )
        with patch("main.inspect_account_status", return_value=mock_report):
            code = run_account_status_check(cfg, logging.getLogger("test_cli"))
            self.assertEqual(code, 2)

    def test_worker_and_gui_dispatch_account_status_job(self):
        cfg = BotConfig(
            email="test@example.com",
            password="secret",
            max_posts_per_run=3,
            cooldown_hours=1,
            headless=False,
            headless_mode="offscreen",
        )

        mock_report = AccountStatusReport(
            overall_state=AccountRestrictionState.HEALTHY,
            pages=[],
        )
        captured = []
        with patch("gui.worker.inspect_account_status", return_value=mock_report):
            worker = BotWorkerThread(
                config=cfg,
                check_account_status=True,
                completion_callback=captured.append,
            )
            worker.run()

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][0]["status"], "ACCOUNT_STATUS")
        self.assertEqual(captured[0][0]["account_state"], "HEALTHY")

        with patch("gui.orchestrator.BotWorkerThread"), patch("gui.orchestrator.BotConfig.from_env", return_value=cfg):
            gui = MagicMock(spec=FacebookBotGUI)
            gui.config = cfg
            gui.history_file = REPO_DIR / "json" / "history.json"
            gui.env_file = REPO_DIR / "nonexistent_test.env"
            gui.dispatcher = JobDispatcher()
            gui.logger = MagicMock()
            gui.stop_event = MagicMock()
            gui.btn_login = MagicMock()
            gui.btn_logout = MagicMock()
            gui.btn_stop = MagicMock()
            gui.card_status = MagicMock()
            gui.tree_groups = MagicMock()
            gui.tree_groups.get_children.return_value = []
            gui.posts = []
            gui.spn_batch = MagicMock()
            gui.spn_batch.get.return_value = "3"
            gui.var_headless = MagicMock()
            gui.var_headless.get.return_value = False
            gui._sync_active_draft_from_controls = MagicMock()
            gui._load_config_state = MagicMock()

            FacebookBotGUI._launch_worker(gui, dry_run=False, check_dom=False, check_account_status=True)
            jobs = gui.dispatcher.get_jobs()
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].job_type, "ACCOUNT_STATUS")
            gui.dispatcher.cancel_all()


if __name__ == "__main__":
    unittest.main()
