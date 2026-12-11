"""
Unit Tests for GUI Multi-User Switcher (Cách B), Parallel Launch, and GUI Startup/Teardown Lifecycle.
Runs 100% independently without opening Chrome.
"""

import io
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

from facebookbot import FacebookBot
from gui.app import FacebookBotGUI
from gui.tk_compat import TKINTER_AVAILABLE, tk
from services.account_manager import AccountManager
from services.posting_plan import PostItem, save_posts_collection


@unittest.skipUnless(TKINTER_AVAILABLE, "Tkinter not available in this Python environment")
class TestGUIMultiAccountWorkspace(unittest.TestCase):
    """Tests GUI User Switcher (Cách B), isolated state reload, parallel per-account launch, and clean lifecycle."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name).resolve()
        self.env_file = self.base_path / ".env"
        self.env_file.write_text("EMAIL=main@example.com\nPASSWORD=main_pass\nDEBUG_PORT=9224\n", encoding="utf-8")
        (self.base_path / "json").mkdir(parents=True, exist_ok=True)
        (self.base_path / "json" / "links.json").write_text(
            json.dumps({"groups": [{"url": "https://www.facebook.com/groups/main_grp", "name": "Main Group"}]}),
            encoding="utf-8",
        )
        save_posts_collection(
            self.base_path / "json" / "posts.json",
            [PostItem(id="p_main", name="Bài Main", content="Nội dung Main", is_selected=True, status="ready")],
        )
        (self.base_path / "json" / "history.json").write_text("{}", encoding="utf-8")
        (self.base_path / "json" / "selectors.json").write_text('{"content_bar": ["//div"]}', encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_gui_switch_user_reloads_isolated_data_and_keeps_4_tabs(self):
        """Switching active user reloads Config, Groups, and Drafts while preserving 4-tab layout (Cách B)."""
        try:
            acct_mgr = AccountManager(data_dir=self.base_path, base_dir=self.base_path)
            shop_a = acct_mgr.create_account("Shop A", email="shopa@example.com", password="passA")
            shop_a.links_file.write_text(
                json.dumps({"groups": [{"url": "https://www.facebook.com/groups/shop_a_grp", "name": "Shop A Group"}]}),
                encoding="utf-8",
            )
            save_posts_collection(
                shop_a.posts_file,
                [PostItem(id="p_shop_a", name="Bài Shop A", content="Nội dung riêng Shop A", is_selected=True, status="ready")],
            )

            app = FacebookBotGUI(config_path=str(self.env_file))
            app.withdraw()

            # Cách B preserves exactly 4 tabs + shows multi-account widgets
            self.assertEqual(app.notebook.index("end"), 4)
            self.assertTrue(hasattr(app, "cbo_active_account"))
            self.assertTrue(hasattr(app, "tree_accounts"))
            self.assertEqual(len(app.tree_accounts.get_children()), 2)

            # Initially on default
            self.assertEqual(app.active_account_id, "default")
            self.assertEqual(app.cfg_entries["EMAIL"].get(), "main@example.com")
            self.assertIn("Nội dung Main", app.txt_content.get("1.0", "end-1c"))

            # Switch to Shop A
            app._switch_active_account(shop_a.id)
            self.assertEqual(app.active_account_id, shop_a.id)
            self.assertEqual(app.cfg_entries["EMAIL"].get(), "shopa@example.com")
            self.assertEqual(app.cfg_entries["DEBUG_PORT"].get(), "9225")
            self.assertIn("Nội dung riêng Shop A", app.txt_content.get("1.0", "end-1c"))
            children = app.tree_groups.get_children()
            self.assertEqual(len(children), 1)
            self.assertEqual(app._get_group_url_from_item(children[0]), "https://www.facebook.com/groups/shop_a_grp")

            app.destroy()
        except tk.TclError as tcl_err:
            self.skipTest(f"Tkinter display not available in this environment: {tcl_err}")

    def test_gui_parallel_launch_runs_different_users_with_distinct_configs(self):
        """Launching two users runs them concurrently on independent lanes with separate posts & groups."""
        try:
            acct_mgr = AccountManager(data_dir=self.base_path, base_dir=self.base_path)
            shop_a = acct_mgr.create_account("Shop A", email="shopa@example.com", password="passA")
            shop_a.links_file.write_text(
                json.dumps({"groups": [{"url": "https://www.facebook.com/groups/shop_a_grp", "name": "Shop A Group"}]}),
                encoding="utf-8",
            )
            save_posts_collection(
                shop_a.posts_file,
                [PostItem(id="p_a", name="Bài A", content="Nội dung A", is_selected=True, status="ready")],
            )

            app = FacebookBotGUI(config_path=str(self.env_file))
            app.withdraw()

            barrier = threading.Barrier(2, timeout=3.0)
            captured_calls = {}
            lock = threading.Lock()

            def fake_worker_ctor(**kwargs):
                cfg = kwargs["config"]
                mock_w = MagicMock()
                mock_w.duration_str = "1s"

                def fake_run():
                    with lock:
                        captured_calls[cfg.account_id] = {
                            "profile_dir": cfg.profile_dir,
                            "debug_port": cfg.debug_port,
                            "post_content": kwargs.get("post_content"),
                            "target_links": kwargs.get("target_links"),
                            "posting_tasks": kwargs.get("posting_tasks"),
                        }
                    barrier.wait()
                    kwargs["completion_callback"]([{"status": "SUCCESS", "link": "https://facebook.com/groups/1"}])

                mock_w.run.side_effect = fake_run
                return mock_w

            with patch("gui.orchestrator.BotWorkerThread", side_effect=fake_worker_ctor), \
                 patch("gui.orchestrator.messagebox.showinfo"):
                app._launch_accounts_batch(["default", shop_a.id])

                deadline = time.time() + 3.0

                def _poll_done():
                    if (len(captured_calls) == 2 and not app.dispatcher.is_running) or time.time() >= deadline:
                        app.quit()
                    else:
                        app.after(30, _poll_done)

                app.after(30, _poll_done)
                app.mainloop()

            self.assertEqual(set(captured_calls.keys()), {"default", shop_a.id})
            self.assertEqual(captured_calls["default"]["debug_port"], 9224)
            self.assertEqual(captured_calls[shop_a.id]["debug_port"], 9225)
            self.assertNotEqual(captured_calls["default"]["profile_dir"], captured_calls[shop_a.id]["profile_dir"])
            self.assertEqual(captured_calls["default"]["post_content"], "Nội dung Main")
            self.assertEqual(captured_calls[shop_a.id]["post_content"], "Nội dung A")
            self.assertEqual(captured_calls["default"]["posting_tasks"][0].group_url, "https://www.facebook.com/groups/main_grp")
            self.assertEqual(captured_calls[shop_a.id]["posting_tasks"][0].group_url, "https://www.facebook.com/groups/shop_a_grp")

            app.destroy()
        except tk.TclError as tcl_err:
            self.skipTest(f"Tkinter display not available in this environment: {tcl_err}")

    def test_gui_startup_and_sequential_destroy_clean_timers_and_logger(self):
        """Isolated startup + update() succeeds and sequential destroy() leaks no timers, Tcl errors, or log handlers."""
        try:
            root_logger = logging.getLogger()
            stderr_buf = io.StringIO()
            with patch.object(sys, "stderr", stderr_buf):
                app1 = FacebookBotGUI(config_path=str(self.env_file))
                app1.withdraw()
                app1.update()
                h1 = app1.queue_handler
                self.assertIn(h1, root_logger.handlers)
                self.assertGreater(len(app1._after_ids), 0)
                app1.destroy()

                self.assertNotIn(h1, root_logger.handlers)
                self.assertEqual(len(app1._after_ids), 0)

                time.sleep(0.15)

                app2 = FacebookBotGUI(config_path=str(self.env_file))
                app2.withdraw()
                app2.update()
                h2 = app2.queue_handler
                self.assertIn(h2, root_logger.handlers)
                app2.destroy()

                self.assertNotIn(h2, root_logger.handlers)
                self.assertEqual(len(app2._after_ids), 0)

            self.assertNotIn("invalid command name", stderr_buf.getvalue())
        except tk.TclError as tcl_err:
            self.skipTest(f"Tkinter display not available in this environment: {tcl_err}")

    def test_non_default_account_login_flow_uses_shared_selectors_and_isolated_config(self):
        """Logging in to a non-default account resolves shared selectors.json and preserves account isolation."""
        app = None
        login_thread = None
        try:
            acct_mgr = AccountManager(data_dir=self.base_path, base_dir=self.base_path)
            shop_a = acct_mgr.create_account("Shop A", email="shopa@example.com", password="passA")
            self.assertFalse((shop_a.json_dir / "selectors.json").exists())

            app = FacebookBotGUI(config_path=str(self.env_file))
            app.withdraw()
            app._switch_active_account(shop_a.id)

            captured_bots = []

            def fake_login_interactive(bot_self, *args, **kwargs):
                captured_bots.append(bot_self)
                return True

            with patch.object(FacebookBot, "login_interactive", autospec=True, side_effect=fake_login_interactive), \
                 patch("gui.orchestrator.messagebox.showinfo"), \
                 patch("gui.orchestrator.messagebox.showerror") as mock_err:
                app._start_login_flow()
                login_thread = app.worker_thread
                self.assertIsNotNone(login_thread)
                login_thread.join(timeout=3.0)
                self.assertFalse(login_thread.is_alive())
                app.update()

            mock_err.assert_not_called()
            self.assertEqual(len(captured_bots), 1)
            bot = captured_bots[0]
            self.assertEqual(bot.config.account_id, shop_a.id)
            self.assertEqual(bot.config.selectors_file, self.base_path / "json" / "selectors.json")
            self.assertTrue(bot.config.selectors_file.exists())
            self.assertEqual(bot.selectors_file, str(self.base_path / "json" / "selectors.json"))
            self.assertIn("content_bar", bot.selectors)
            self.assertEqual(bot.config.profile_dir, shop_a.profile_dir)
            self.assertEqual(bot.config.debug_port, shop_a.debug_port)
        except tk.TclError as tcl_err:
            self.skipTest(f"Tkinter display not available in this environment: {tcl_err}")
        finally:
            if app is not None:
                app.stop_event.set()
            if login_thread is not None and login_thread.is_alive():
                login_thread.join(timeout=2.0)
            if app is not None:
                app.destroy()

    def test_non_default_account_launch_worker_uses_shared_selectors_and_isolated_config(self):
        """Launching a worker for a non-default account resolves shared selectors.json and preserves account isolation."""
        app = None
        try:
            acct_mgr = AccountManager(data_dir=self.base_path, base_dir=self.base_path)
            shop_a = acct_mgr.create_account("Shop A", email="shopa@example.com", password="passA")
            shop_a.links_file.write_text(
                json.dumps({"groups": [{"url": "https://www.facebook.com/groups/shop_a_grp", "name": "Shop A Group"}]}),
                encoding="utf-8",
            )
            save_posts_collection(
                shop_a.posts_file,
                [PostItem(id="p_a", name="Bài A", content="Nội dung A", is_selected=True, status="ready")],
            )
            self.assertFalse((shop_a.json_dir / "selectors.json").exists())

            app = FacebookBotGUI(config_path=str(self.env_file))
            app.withdraw()
            app._switch_active_account(shop_a.id)

            with patch("gui.orchestrator.BotWorkerThread") as mock_worker_cls, \
                 patch.object(app.dispatcher, "submit_job") as mock_submit, \
                 patch("gui.orchestrator.messagebox.showerror") as mock_err, \
                 patch("gui.orchestrator.messagebox.showwarning") as mock_warn:
                app._launch_worker(dry_run=True, check_dom=False)
                mock_err.assert_not_called()
                mock_warn.assert_not_called()
                mock_submit.assert_called_once()
                self.assertEqual(mock_submit.call_args.kwargs["account_id"], shop_a.id)
                target_fn = mock_submit.call_args.kwargs["target_fn"]
                target_fn(MagicMock())
                app.update()

            worker_config = mock_worker_cls.call_args.kwargs["config"]
            self.assertEqual(worker_config.account_id, shop_a.id)
            self.assertEqual(worker_config.selectors_file, self.base_path / "json" / "selectors.json")
            self.assertTrue(worker_config.selectors_file.exists())
            self.assertEqual(worker_config.profile_dir, shop_a.profile_dir)
            self.assertEqual(worker_config.debug_port, shop_a.debug_port)
        except tk.TclError as tcl_err:
            self.skipTest(f"Tkinter display not available in this environment: {tcl_err}")
        finally:
            if app is not None:
                app.destroy()


if __name__ == "__main__":
    unittest.main()
