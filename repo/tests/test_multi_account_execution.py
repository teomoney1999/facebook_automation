"""
Unit Tests for Phase 2: Parallel Multi-Account Lanes, Worker Task Forwarding & CLI Subprocess Runner.
Runs 100% independently without opening Chrome.
"""

import json
import logging
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from config import BotConfig
from facebookbot import FacebookBot
from gui.worker import BotWorkerThread
from main import ProcessLock, parse_arguments, run_multi_accounts_cli, _strip_multi_account_flags
from services.account_manager import AccountManager
from services.job_dispatcher import JobDispatcher, JobItem, JobStatus
from services.post_verifier import PostStatus, PostVerificationResult
from services.posting_plan import PostingTask


class TestMultiAccountExecution(unittest.TestCase):
    """Tests per-account parallel lanes, pause/stop isolation, worker forwarding, and CLI."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name).resolve()
        self.data_dir = self.tmp_path / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "json").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "json" / "selectors.json").write_text('{"content_bar": ["//div"]}', encoding="utf-8")
        (self.data_dir / ".env").write_text("EMAIL=def@example.com\nPASSWORD=defpass\n", encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_job_dispatcher_runs_different_accounts_in_parallel_and_same_account_sequentially(self):
        """Different account lanes execute concurrently while same-account jobs serialize."""
        dispatcher = JobDispatcher()
        barrier = threading.Barrier(2, timeout=2.0)
        acc1_trace = []

        def parallel_task(job: JobItem):
            # Both acc_1 and acc_2 must reach barrier simultaneously -> proves parallelism
            barrier.wait()

        def acc1_followup(job: JobItem):
            acc1_trace.append("followup")

        def acc1_first(job: JobItem):
            acc1_trace.append("first_start")
            barrier.wait()
            time.sleep(0.05)
            acc1_trace.append("first_end")

        j1 = dispatcher.submit_job("Acc1 Job1", "POST", acc1_first, account_id="acc_1")
        j1_seq = dispatcher.submit_job("Acc1 Job2", "POST", acc1_followup, account_id="acc_1")
        j2 = dispatcher.submit_job("Acc2 Job1", "POST", parallel_task, account_id="acc_2")

        for _ in range(60):
            if all(j.status == JobStatus.COMPLETED for j in (j1, j1_seq, j2)):
                break
            time.sleep(0.05)

        self.assertEqual(j1.status, JobStatus.COMPLETED)
        self.assertEqual(j1_seq.status, JobStatus.COMPLETED)
        self.assertEqual(j2.status, JobStatus.COMPLETED)
        self.assertEqual(acc1_trace, ["first_start", "first_end", "followup"])
        dispatcher.cancel_all()

    def test_pause_resume_and_cancel_isolated_per_account(self):
        """Pausing or cancelling acc_1 must not affect acc_2 running in parallel."""
        dispatcher = JobDispatcher()
        acc1_started = threading.Event()
        acc2_finished = threading.Event()

        def acc1_task(job: JobItem):
            acc1_started.set()
            while not job.stop_event.is_set():
                if job.pause_event.is_set():
                    time.sleep(0.02)
                    continue
                time.sleep(0.02)

        def acc2_task(job: JobItem):
            time.sleep(0.05)
            acc2_finished.set()

        j1 = dispatcher.submit_job("Acc1 Run", "POST", acc1_task, account_id="acc_1")
        self.assertTrue(acc1_started.wait(timeout=2.0))

        self.assertTrue(dispatcher.pause_account("acc_1"))
        self.assertEqual(j1.status, JobStatus.PAUSED)
        self.assertTrue(j1.pause_event.is_set())

        j2 = dispatcher.submit_job("Acc2 Run", "POST", acc2_task, account_id="acc_2")
        self.assertTrue(acc2_finished.wait(timeout=2.0))
        self.assertEqual(j2.status, JobStatus.COMPLETED)

        self.assertTrue(dispatcher.resume_account("acc_1"))
        self.assertEqual(j1.status, JobStatus.RUNNING)
        self.assertFalse(j1.pause_event.is_set())

        self.assertTrue(dispatcher.cancel_account("acc_1"))
        for _ in range(30):
            if j1.status == JobStatus.CANCELLED:
                break
            time.sleep(0.02)
        self.assertEqual(j1.status, JobStatus.CANCELLED)

    @patch("gui.worker.FacebookBot")
    def test_worker_thread_forwards_per_account_content_tasks_and_pause_event(self, mock_bot_cls):
        """BotWorkerThread passes posting_tasks, post_content, and pause_event when supplied."""
        mock_bot = MagicMock()
        mock_bot.run.return_value = [{"status": "SUCCESS", "link": "https://facebook.com/groups/g1"}]
        mock_bot_cls.return_value = mock_bot

        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.tmp_path)
        acc = acct_mgr.create_account("Shop B", email="b@example.com", password="passB")
        cfg = acct_mgr.resolve_bot_config(acc.id)

        tasks = [
            PostingTask(
                index=1,
                group_url="https://facebook.com/groups/g1",
                group_name="G1",
                post_id="p_b",
                post_name="Bài B",
                content="Nội dung riêng của B",
                images=[],
            )
        ]
        stop_evt = threading.Event()
        pause_evt = threading.Event()

        worker = BotWorkerThread(
            config=cfg,
            custom_batch_size=1,
            stop_event=stop_evt,
            pause_event=pause_evt,
            post_content="Nội dung riêng của B",
            posting_tasks=tasks,
            logger=logging.getLogger("test_worker_fwd"),
        )
        worker.run()

        self.assertEqual(mock_bot_cls.call_args.kwargs["post_content"], "Nội dung riêng của B")
        self.assertEqual(mock_bot.run.call_args.kwargs["posting_tasks"], tasks)
        self.assertIs(mock_bot.run.call_args.kwargs["pause_event"], pause_evt)

    def test_facebookbot_loop_honors_pause_and_resume(self):
        """FacebookBot._execute_posting_loop pauses before posting and resumes cleanly when cleared."""
        cfg = BotConfig(
            account_id="acc_pause",
            email="p@example.com",
            password="pass",
            min_delay_between_posts=0.0,
            max_delay_between_posts=0.0,
            base_dir=self.tmp_path,
            data_dir=self.data_dir,
        )
        bot = FacebookBot(config=cfg, selectors={"content_bar": ["//div"]}, custom_logger=logging.getLogger("test_pause"))
        pause_evt = threading.Event()
        stop_evt = threading.Event()
        pause_evt.set()

        mock_driver = MagicMock()
        mock_verifier = MagicMock()
        called = []

        def fake_post(driver, verifier, group_url, content, images=None, stop_event=None):
            called.append((group_url, content))
            return PostVerificationResult(status=PostStatus.SUCCESS, message="OK")

        with patch.object(bot, "post_to_group", side_effect=fake_post):
            res_holder = []

            def runner():
                res = bot._execute_posting_loop(
                    mock_driver,
                    mock_verifier,
                    ["https://www.facebook.com/groups/1"],
                    "Hello",
                    [],
                    [None],
                    stop_evt,
                    None,
                    pause_event=pause_evt,
                )
                res_holder.append(res)

            th = threading.Thread(target=runner)
            th.start()
            time.sleep(0.1)
            # Still paused -> must not have posted yet
            self.assertEqual(called, [])
            pause_evt.clear()
            th.join(timeout=2.0)

        self.assertEqual(len(called), 1)
        self.assertEqual(res_holder[0][0]["account_id"], "acc_pause")

    def test_per_account_process_locks_do_not_block_each_other(self):
        """Separate accounts own separate bot.lock files and do not block each other."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.tmp_path)
        acc_a = acct_mgr.create_account("Lock A", email="a@example.com", password="pA")
        acc_b = acct_mgr.create_account("Lock B", email="b@example.com", password="pB")

        lock_a = ProcessLock(acc_a.lock_file)
        lock_b = ProcessLock(acc_b.lock_file)
        lock_a_dup = ProcessLock(acc_a.lock_file)

        self.assertTrue(lock_a.acquire())
        self.assertTrue(lock_b.acquire())
        self.assertFalse(lock_a_dup.acquire())

        lock_a.release()
        lock_b.release()

    def test_cli_multi_account_arguments_and_subprocess_aggregation(self):
        """Verifies --account / --accounts / --list-accounts flags and subprocess exit aggregation."""
        with patch.object(sys, "argv", ["main.py", "--accounts", "default,acc_2", "--dry-run", "--headless"]):
            args = parse_arguments()
            self.assertEqual(args.accounts, "default,acc_2")
            self.assertTrue(args.dry_run)
            self.assertTrue(args.headless)

        cleaned = _strip_multi_account_flags(["--accounts", "default,acc_2", "--dry-run", "--all-accounts", "--headless"])
        self.assertEqual(cleaned, ["--dry-run", "--headless"])

        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.tmp_path)
        acc_2 = acct_mgr.create_account("User 2", email="u2@example.com", password="p2")

        p1 = MagicMock()
        p1.pid = 1001
        p1.wait.return_value = 0
        p2 = MagicMock()
        p2.pid = 1002
        p2.wait.return_value = 2  # ACTION_BLOCKED

        with patch("main.subprocess.Popen", side_effect=[p1, p2]) as mock_popen:
            code = run_multi_accounts_cli(
                ["default", acc_2.id],
                raw_argv=["--accounts", f"default,{acc_2.id}", "--dry-run"],
                acct_mgr=acct_mgr,
            )
            self.assertEqual(code, 2)
            self.assertEqual(mock_popen.call_count, 2)
            cmd0 = mock_popen.call_args_list[0].args[0]
            cmd1 = mock_popen.call_args_list[1].args[0]
            self.assertIn("--account", cmd0)
            self.assertIn("default", cmd0)
            self.assertIn("--dry-run", cmd0)
            self.assertIn(acc_2.id, cmd1)


if __name__ == "__main__":
    unittest.main()
