"""
Unit Tests for Phase 1: Multi-Account (User Workspace) Data, Config & Logger Isolation.
Runs 100% independently without opening Chrome.
"""

import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from config import BotConfig, ConfigurationError
from facebookbot import FacebookBot
from helpers.logger import get_account_logger
from services.account_manager import AccountManager, DEFAULT_ACCOUNT_ID
from services.posting_plan import PostItem, save_posts_collection
from services.state_manager import StateManager


class TestMultiAccountIsolation(unittest.TestCase):
    """Verifies strict workspace isolation and backward compatibility with legacy default account."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name).resolve()
        self.base_dir = self.tmp_path / "bundle"
        self.data_dir = self.tmp_path / "user_data"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Seed shared selectors.json in data_dir
        (self.data_dir / "json").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "json" / "selectors.json").write_text(
            json.dumps({"content_bar": ["//div"], "create_post_modal": ["//div"], "post_button": ["//button"]}),
            encoding="utf-8",
        )
        # Seed legacy default .env and history
        (self.data_dir / ".env").write_text(
            "EMAIL=legacy@example.com\nPASSWORD=legacy_pass\nDEBUG_PORT=9224\n",
            encoding="utf-8",
        )

    def tearDown(self):
        # Close any test file handlers created under FacebookBot.account.*
        parent = logging.getLogger("FacebookBot.account")
        for acc_name, logger_obj in list(logging.Logger.manager.loggerDict.items()):
            if isinstance(logger_obj, logging.Logger) and acc_name.startswith("FacebookBot.account"):
                for h in list(logger_obj.handlers):
                    h.close()
                    logger_obj.removeHandler(h)
        for h in list(parent.handlers):
            h.close()
            parent.removeHandler(h)
        self.temp_dir.cleanup()

    def test_legacy_default_account_keeps_root_paths_and_cooldown(self):
        """Legacy 'default' user keeps exact root paths and existing 24h cooldown without migration loss."""
        legacy_mgr = StateManager(self.data_dir / "json" / "history.json")
        legacy_mgr.record_post("https://www.facebook.com/groups/legacy_grp", "SUCCESS")

        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        accounts = acct_mgr.list_accounts()
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].id, DEFAULT_ACCOUNT_ID)
        self.assertTrue(accounts[0].is_legacy)
        self.assertEqual(accounts[0].profile_dir, self.data_dir / "FacebookBotProfile")
        self.assertEqual(accounts[0].history_file, self.data_dir / "json" / "history.json")
        self.assertEqual(accounts[0].debug_port, 9224)

        cfg = acct_mgr.resolve_bot_config(DEFAULT_ACCOUNT_ID)
        self.assertEqual(cfg.profile_dir, self.data_dir / "FacebookBotProfile")
        self.assertEqual(cfg.email, "legacy@example.com")

        # Cooldown preserved
        check_mgr = StateManager(accounts[0].history_file)
        in_cd, _ = check_mgr.is_in_cooldown("https://www.facebook.com/groups/legacy_grp")
        self.assertTrue(in_cd)

    def test_create_multiple_users_isolated_paths_and_unique_ports(self):
        """Creating additional users provisions isolated workspaces and distinct debug ports."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("Nguyễn Văn A", email="a@example.com", password="passA")
        acc_b = acct_mgr.create_account("Nguyễn Văn B", email="b@example.com", password="passB")

        self.assertNotEqual(acc_a.id, acc_b.id)
        self.assertEqual(acc_a.debug_port, 9225)
        self.assertEqual(acc_b.debug_port, 9226)
        self.assertEqual(acc_a.account_dir, self.data_dir / "accounts" / acc_a.id)
        self.assertEqual(acc_b.account_dir, self.data_dir / "accounts" / acc_b.id)
        self.assertTrue(acc_a.links_file.is_file())
        self.assertTrue(acc_a.posts_file.is_file())
        self.assertTrue(acc_a.history_file.is_file())
        self.assertTrue(acc_a.profile_dir.is_dir())

        # Duplicate port rejected
        with self.assertRaises(ConfigurationError):
            acct_mgr.create_account("User C", debug_port=9225)

    def test_from_env_does_not_leak_credentials_across_accounts_in_same_process(self):
        """Loading multiple account .env files sequentially must never pollute os.environ or bleed fields."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("User A", email="user_a@example.com", password="secretA")
        acc_b = acct_mgr.create_account("User B", email="user_b@example.com", password="secretB")

        prior_email = os.environ.get("EMAIL")
        cfg_default = acct_mgr.resolve_bot_config("default")
        cfg_a = acct_mgr.resolve_bot_config(acc_a.id)
        cfg_b = acct_mgr.resolve_bot_config(acc_b.id)

        self.assertEqual(cfg_default.email, "legacy@example.com")
        self.assertEqual(cfg_default.debug_port, 9224)
        self.assertEqual(cfg_a.email, "user_a@example.com")
        self.assertEqual(cfg_a.password, "secretA")
        self.assertEqual(cfg_a.debug_port, 9225)
        self.assertEqual(cfg_b.email, "user_b@example.com")
        self.assertEqual(cfg_b.password, "secretB")
        self.assertEqual(cfg_b.debug_port, 9226)
        self.assertEqual(os.environ.get("EMAIL"), prior_email)

    def test_cooldown_and_account_blocked_isolated_per_user(self):
        """Cooldown 24h and account_blocked_until on User A must not restrict User B on the same group."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("User A", email="a@example.com", password="pA")
        acc_b = acct_mgr.create_account("User B", email="b@example.com", password="pB")

        shared_group = "https://www.facebook.com/groups/shared_market"
        sm_a = StateManager(acc_a.history_file)
        sm_b = StateManager(acc_b.history_file)

        sm_a.record_post(shared_group, "SUCCESS")
        sm_a.mark_account_blocked(24)

        self.assertTrue(sm_a.is_in_cooldown(shared_group)[0])
        self.assertTrue(sm_a.is_account_blocked()[0])
        self.assertFalse(sm_b.is_in_cooldown(shared_group)[0])
        self.assertFalse(sm_b.is_account_blocked()[0])

    def test_per_account_posts_groups_and_images_isolation(self):
        """Non-default user uses its own posts/groups/images and ignores legacy repo/images/."""
        (self.base_dir / "images").mkdir(parents=True, exist_ok=True)
        (self.base_dir / "images" / "legacy_only.png").write_bytes(b"png")

        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("Shop A", email="a@example.com", password="pA")
        acc_a.links_file.write_text(
            json.dumps({"groups": [{"url": "https://www.facebook.com/groups/shop_a_1"}]}),
            encoding="utf-8",
        )
        save_posts_collection(
            acc_a.posts_file,
            [PostItem(id="p1", name="Bài Shop A", content="Nội dung Shop A", images=[], is_selected=True, status="ready")],
        )

        cfg_a = acct_mgr.resolve_bot_config(acc_a.id)
        bot_a = FacebookBot(config=cfg_a)
        eligible, content, images, _, err = bot_a._resolve_posting_inputs(custom_batch_size=5)

        self.assertIsNone(err)
        self.assertEqual(eligible, ["https://www.facebook.com/groups/shop_a_1"])
        self.assertEqual(content, "Nội dung Shop A")
        self.assertEqual(images, [])  # Did NOT attach legacy_only.png from base_dir/images
        self.assertEqual(Path(bot_a.selectors_file), self.data_dir / "json" / "selectors.json")

    def test_account_loggers_write_to_separate_files(self):
        """Logs emitted by User A and User B are strictly separated into their own bot.log files."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("User Log A", email="a@example.com", password="pA")
        acc_b = acct_mgr.create_account("User Log B", email="b@example.com", password="pB")

        log_a = get_account_logger(acc_a.id, acc_a.logs_dir / "bot.log")
        log_b = get_account_logger(acc_b.id, acc_b.logs_dir / "bot.log")

        log_a.info("ONLY_IN_USER_A")
        log_b.info("ONLY_IN_USER_B")
        for h in log_a.handlers + log_b.handlers:
            h.flush()

        txt_a = (acc_a.logs_dir / "bot.log").read_text(encoding="utf-8")
        txt_b = (acc_b.logs_dir / "bot.log").read_text(encoding="utf-8")

        self.assertIn("ONLY_IN_USER_A", txt_a)
        self.assertNotIn("ONLY_IN_USER_B", txt_a)
        self.assertIn("ONLY_IN_USER_B", txt_b)
        self.assertNotIn("ONLY_IN_USER_A", txt_b)

    def test_delete_account_protects_default_and_purges_custom_user(self):
        """Default account cannot be deleted; custom account is removed cleanly."""
        acct_mgr = AccountManager(data_dir=self.data_dir, base_dir=self.base_dir)
        acc_a = acct_mgr.create_account("Temp User", email="tmp@example.com", password="pT")

        with self.assertRaises(ConfigurationError):
            acct_mgr.delete_account(DEFAULT_ACCOUNT_ID)

        self.assertTrue(acc_a.account_dir.exists())
        acct_mgr.delete_account(acc_a.id, purge_files=True)
        self.assertFalse(acc_a.account_dir.exists())
        self.assertEqual([a.id for a in acct_mgr.list_accounts()], [DEFAULT_ACCOUNT_ID])


if __name__ == "__main__":
    unittest.main()
