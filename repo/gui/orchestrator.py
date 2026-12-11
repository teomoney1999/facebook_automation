"""
Bot execution orchestration, login/logout, and single/multi-account worker dispatch mixin.
"""

from __future__ import annotations

import dataclasses
import os
import threading
from typing import Any, Callable, Dict, List, Optional

from config import BotConfig
from facebookbot import FacebookBot
from gui.tk_compat import messagebox, tk
from gui.worker import BotWorkerThread
from helpers.common_helpers import load_group_targets
from helpers.logger import get_account_logger
from services.account_manager import AccountManager, DEFAULT_ACCOUNT_ID
from services.job_dispatcher import JobItem, JobStatus
from services.posting_plan import build_round_robin_plan, load_posts_collection
from services.state_manager import StateManager


class BotOrchestratorMixin:
    """Mixin coordinating single/multi-account worker dispatch, login/logout, and bot events."""

    def _ui_call(self, fn: Callable[[], Any]) -> None:
        """Schedules a UI callback onto the Tkinter main thread if the window is still alive."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        if hasattr(self, "_schedule_after"):
            self._schedule_after(0, fn)
            return

        def _safe():
            if getattr(self, "_is_destroyed", False) is True:
                return
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            fn()

        try:
            self.after(0, _safe)
        except Exception:
            pass

    def _start_bot_flow(self):
        """Initiates production posting workflow (targets selected groups if any, else all groups)."""
        selected = self.tree_groups.selection() if hasattr(self, "tree_groups") else ()
        if selected:
            self._start_post_to_selected_groups()
        else:
            self._launch_worker(dry_run=False, check_dom=False)

    def _start_dry_run_flow(self):
        """Initiates dry-run simulation."""
        self._launch_worker(dry_run=True, check_dom=False)

    def _start_dom_check_flow(self):
        """Initiates DOM health canary inspection."""
        self._launch_worker(dry_run=False, check_dom=True)

    def _start_account_status_flow(self):
        """Initiates read-only Account Status & Support Inbox inspection."""
        self._launch_worker(dry_run=False, check_dom=False, check_account_status=True)

    def _start_login_flow(self):
        """Launches interactive login in a worker thread to authenticate Facebook."""
        is_busy = (self.worker_thread and self.worker_thread.is_alive()) or (
            hasattr(self, "dispatcher") and self.dispatcher.is_running
        )
        if is_busy:
            messagebox.showwarning("Đang Chạy", "Bot đang thực thi các tác vụ. Vui lòng đợi hoặc bấm Dừng trước khi đăng nhập.")
            return

        try:
            if hasattr(self, "cfg_entries") and "EMAIL" in self.cfg_entries and "PASSWORD" in self.cfg_entries:
                new_email = self.cfg_entries["EMAIL"].get().strip()
                new_pwd = self.cfg_entries["PASSWORD"].get().strip()
                if new_email and new_pwd and (new_email != self.config.email or new_pwd != self.config.password):
                    self._save_env_config()
            self._load_config_state()
            self.config = BotOrchestratorMixin._reload_validated_config(self)
        except Exception as err:
            messagebox.showerror("Lỗi Cấu Hình", f"Cấu hình lỗi: {err}")
            return

        self.stop_event.clear()
        self.btn_start.configure(state="disabled")
        self.btn_login.configure(state="disabled")
        self.btn_logout.configure(state="disabled")
        self.btn_dryrun.configure(state="disabled")
        self.btn_canary.configure(state="disabled")
        if hasattr(self, "btn_account_status"):
            self.btn_account_status.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.card_status.val_label.config(text="🔑 ĐANG ĐĂNG NHẬP")  # type: ignore

        def _task():
            try:
                bot = FacebookBot(config=self.config, custom_logger=self.logger)

                def _gui_prompt() -> bool:
                    result = [False]
                    ev = threading.Event()

                    def _ask():
                        ans = messagebox.askokcancel(
                            "🔑 Xác Nhận Đăng Nhập Facebook",
                            "Trình duyệt Chrome của bot đã được mở.\n\n"
                            "1. Vui lòng kiểm tra màn hình Chrome và đăng nhập vào tài khoản Facebook.\n"
                            "2. Hoàn tất mã xác thực 2FA hoặc CAPTCHA (nếu có).\n"
                            "3. Khi đã vào được trang chủ (Bảng tin) Facebook, nhấn 'OK' tại đây để lưu phiên đăng nhập.\n\n"
                            "Nhấn 'Cancel' nếu muốn hủy bỏ.",
                        )
                        result[0] = bool(ans)
                        ev.set()

                    self._ui_call(_ask)
                    while not ev.is_set():
                        if self.stop_event.is_set() or getattr(self, "_is_destroyed", False) is True:
                            return False
                        ev.wait(timeout=0.3)
                    return result[0]

                success = bot.login_interactive(
                    auto_fill=True,
                    on_ready_prompt=_gui_prompt,
                    stop_event=self.stop_event,
                )
                if success:
                    self.logger.info("🎉 [GUI] Phiên đăng nhập Facebook đã được lưu thành công vào profile.")
                    self._ui_call(lambda: messagebox.showinfo("Thành Công", "Đăng nhập Facebook thành công! Phiên đã được lưu vào profile."))
                elif self.stop_event.is_set():
                    self.logger.warning("🛑 [GUI] Đã hủy phiên đăng nhập Facebook theo yêu cầu dừng khẩn cấp.")
                else:
                    self.logger.warning("⚠️ [GUI] Chưa thể xác thực phiên đăng nhập Facebook.")
                    self._ui_call(lambda: messagebox.showwarning("Chưa Đăng Nhập", "Chưa phát hiện phiên đăng nhập hợp lệ. Vui lòng thử lại."))
            except Exception as e:
                self.logger.error("❌ Lỗi trong phiên đăng nhập: %s", e)
                self._ui_call(lambda err=e: messagebox.showerror("Lỗi", f"Lỗi đăng nhập: {err}"))
            finally:
                self._ui_call(self._restore_ui_after_login)

        t = threading.Thread(target=_task, daemon=True, name="LoginWorkerThread")
        self.worker_thread = t  # type: ignore
        t.start()

    def _restore_ui_after_login(self):
        """Restores UI controls after interactive login completes."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        self.btn_start.configure(state="normal")
        self.btn_login.configure(state="normal")
        self.btn_logout.configure(state="normal")
        self.btn_dryrun.configure(state="normal")
        self.btn_canary.configure(state="normal")
        if hasattr(self, "btn_account_status"):
            self.btn_account_status.configure(state="normal")
        self._set_scan_buttons_state("normal")
        self.btn_stop.configure(state="disabled")
        if self.stop_event.is_set():
            self.card_status.val_label.config(text="🛑 ĐÃ DỪNG")  # type: ignore
        else:
            self.card_status.val_label.config(text="🟢 IDLE")  # type: ignore
        self.worker_thread = None
        if hasattr(self, "_refresh_account_selector"):
            self._refresh_account_selector()
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()

    def _start_logout_flow(self):
        """Purges Facebook session out of Chrome profile to allow switching accounts."""
        is_busy = (self.worker_thread and self.worker_thread.is_alive()) or (
            hasattr(self, "dispatcher") and self.dispatcher.is_running
        )
        if is_busy:
            messagebox.showwarning("Đang Chạy", "Bot đang thực thi các tác vụ. Vui lòng dừng các tác vụ trước khi đăng xuất.")
            return

        ans = messagebox.askyesno(
            "🚪 Xác Nhận Đăng Xuất",
            "Bạn có chắc muốn đăng xuất tài khoản Facebook hiện tại bằng cách xóa session khỏi Chrome?\n\n"
            "Thao tác này sẽ xóa sạch cookies và phiên lưu trong Chrome profile, giúp bạn sẵn sàng nhập và đăng nhập tài khoản khác.",
        )
        if not ans:
            return

        try:
            bot = FacebookBot(config=self.config, custom_logger=self.logger)
            bot.logout()
            self.card_status.val_label.config(text="🚪 ĐÃ ĐĂNG XUẤT")  # type: ignore
            self.logger.info("🎉 [GUI] Đã đăng xuất Facebook thành công. Session Chrome đã được xóa sạch.")
            if hasattr(self, "_refresh_account_selector"):
                self._refresh_account_selector()
            if hasattr(self, "_refresh_accounts_panel"):
                self._refresh_accounts_panel()
            messagebox.showinfo(
                "Đã Đăng Xuất",
                "Đã đăng xuất Facebook thành công!\nPhiên lưu (session & cookies) trong Chrome đã được dọn sạch.\n\n"
                "Bạn có thể vào tab 'Cấu Hình Hệ Thống' để đổi Email/Mật khẩu của tài khoản mới rồi nhấn Đăng Nhập lại.",
            )
        except Exception as e:
            self.logger.error("❌ Lỗi khi đăng xuất Facebook: %s", e)
            messagebox.showerror("Lỗi Đăng Xuất", f"Không thể xóa session Chrome: {e}")

    def _reload_validated_config(self) -> BotConfig:
        """Reloads and validates BotConfig for the active account while preserving workspace isolation."""
        acc_id = getattr(self, "active_account_id", DEFAULT_ACCOUNT_ID)
        acct_mgr = getattr(self, "account_manager", None)
        if isinstance(acct_mgr, AccountManager) and acc_id != DEFAULT_ACCOUNT_ID:
            return acct_mgr.resolve_bot_config(acc_id, validate_credentials=True)
        elif isinstance(acct_mgr, AccountManager):
            acc = acct_mgr.get_account(DEFAULT_ACCOUNT_ID)
            return BotConfig.from_env(
                str(self.env_file),
                validate_credentials=True,
                data_dir=acct_mgr.data_dir,
                account_id=acc.id,
                account_dir=acc.account_dir,
            )
        else:
            return BotConfig.from_env(str(self.env_file))

    def _resolve_headless_settings(self) -> tuple[bool, str]:
        """Returns effective (headless, headless_mode) honoring GUI toggle and env override."""
        headless_val = self.var_headless.get() if hasattr(self, "var_headless") else getattr(self.config, "headless", False)
        effective_mode = getattr(self.config, "headless_mode", "offscreen")
        if effective_mode == "new" and not os.environ.get("HEADLESS_MODE"):
            effective_mode = "offscreen"
        return headless_val, effective_mode

    def _submit_account_job(
        self,
        *,
        acc_id: str,
        acc_name: str,
        worker_config: BotConfig,
        worker_logger: Any,
        mode_str: str,
        job_name: str,
        job_type: str,
        total_steps: int,
        dry_run: bool,
        batch_size: int,
        images: Optional[List[str]],
        target_links: List[str],
        post_content: Optional[str],
        posting_tasks: Optional[Any],
        headless_val: bool,
        check_dom: bool = False,
        check_account_status: bool = False,
        join_mode: bool = False,
        join_delay_min: Optional[float] = None,
        join_delay_max: Optional[float] = None,
        track_run_state: bool = False,
    ) -> Optional[JobItem]:
        """Shared submission path for single-account and multi-account worker lanes."""
        self.stop_event.clear()
        self.btn_login.configure(state="disabled")
        self.btn_logout.configure(state="disabled")
        self.btn_stop.configure(state="normal")

        worker_common = dict(
            config=worker_config,
            dry_run=dry_run,
            custom_batch_size=batch_size,
            check_dom=check_dom,
            check_account_status=check_account_status,
            join_mode=join_mode,
            logger=worker_logger,
            images=images,
            target_links=target_links,
            post_content=post_content,
            posting_tasks=posting_tasks,
            join_delay_min=join_delay_min,
            join_delay_max=join_delay_max,
            headless=headless_val,
        )

        if not hasattr(self, "dispatcher"):
            self.worker_thread = BotWorkerThread(
                **worker_common,
                stop_event=self.stop_event,
                event_callback=self._on_bot_event,
                completion_callback=self._on_bot_completed,
            )
            self.worker_thread.start()
            return None

        def _dispatcher_task(job: JobItem):
            self._ui_call(lambda: self.card_status.val_label.config(text=f"🟡 RUNNING ({mode_str})"))  # type: ignore

            def _on_event(event_type: str, data: Dict[str, Any]):
                if event_type == "post_result":
                    idx = data.get("index", 1)
                    tot = data.get("total", job.total_steps or 1)
                    target_url = data.get("link", "")
                    job.update_progress(idx, tot, details=f"Đã xử lý: {target_url[:25]}...")
                    if track_run_state and isinstance(getattr(self, "account_run_states", None), dict):
                        self.account_run_states[acc_id] = {
                            "progress_text": f"{idx}/{tot} ({int(job.progress)}%)",
                        }
                    if hasattr(self, "dispatcher"):
                        self.dispatcher._notify_listeners(job)
                self._on_bot_event(event_type, data)

            def _on_completed(results: List[Dict[str, Any]]):
                if isinstance(getattr(self, "account_workers", None), dict):
                    self.account_workers.pop(acc_id, None)
                if track_run_state and isinstance(getattr(self, "account_run_states", None), dict):
                    succ = sum(
                        1 for r in results
                        if r.get("status") in ("SUCCESS", "JOINED", "ALREADY_JOINED", "JOINED_SUCCESS")
                    )
                    self.account_run_states[acc_id] = {"progress_text": f"{succ}/{len(results)} xong"}
                self._on_bot_completed(results)

            worker = BotWorkerThread(
                **worker_common,
                stop_event=job.stop_event,
                pause_event=job.pause_event,
                event_callback=_on_event,
                completion_callback=_on_completed,
            )
            self.worker_thread = worker
            if isinstance(getattr(self, "account_workers", None), dict):
                self.account_workers[acc_id] = worker
            worker.run()

        job = self.dispatcher.submit_job(
            name=job_name,
            job_type=job_type,
            target_fn=_dispatcher_task,
            total_steps=total_steps,
            account_id=acc_id,
            account_name=acc_name,
        )
        if isinstance(getattr(self, "account_stop_events", None), dict):
            self.account_stop_events[acc_id] = job.stop_event
        return job

    def _launch_worker(
        self,
        dry_run: bool,
        check_dom: bool,
        batch_size: Optional[int] = None,
        join_mode: bool = False,
        custom_targets: Optional[List[str]] = None,
        join_delay_min: Optional[float] = None,
        join_delay_max: Optional[float] = None,
        override_cooldown: bool = False,
        check_account_status: bool = False,
    ):
        """Spawns or dispatches the background worker task via JobDispatcher."""
        try:
            if hasattr(self, "cfg_entries") and "EMAIL" in self.cfg_entries and "PASSWORD" in self.cfg_entries:
                new_email = self.cfg_entries["EMAIL"].get().strip()
                new_pwd = self.cfg_entries["PASSWORD"].get().strip()
                if new_email and new_pwd and (new_email != self.config.email or new_pwd != self.config.password):
                    self._save_env_config()
            self._load_config_state()
            self.config = BotOrchestratorMixin._reload_validated_config(self)
        except Exception as err:
            messagebox.showerror("Lỗi Cấu Hình", f"Không thể khởi động bot vì cấu hình lỗi: {err}")
            return

        self._sync_active_draft_from_controls()
        has_posts = bool(hasattr(self, "posts") and self.posts)
        active_draft = self.posts[self.active_draft_idx] if (has_posts and 0 <= self.active_draft_idx < len(self.posts)) else None
        selected_draft = next((p for p in self.posts if p.is_selected), None) if has_posts else active_draft

        if not join_mode and not check_account_status and not check_dom and has_posts:
            if selected_draft is None:
                messagebox.showwarning(
                    "Chưa Chọn Bài Đăng",
                    "Vui lòng tích chọn 1 bản nháp ('🔘 Chọn bài này để đăng') trước khi chạy!",
                )
                return
            if not (selected_draft.content.strip() or selected_draft.images):
                messagebox.showwarning(
                    "Bài Đăng Trống",
                    f"Bài viết '{selected_draft.name}' đang trống cả nội dung và ảnh!",
                )
                return

        effective_draft = selected_draft or active_draft
        gui_images = effective_draft.images if effective_draft else (list(self.lst_images.get(0, tk.END)) if hasattr(self, "lst_images") else None)
        post_content = effective_draft.content if effective_draft else (self.txt_content.get("1.0", "end-1c") if hasattr(self, "txt_content") else None)
        effective_batch = batch_size or int(self.spn_batch.get() or self.config.max_posts_per_run)

        raw_acc_id = getattr(self, "active_account_id", DEFAULT_ACCOUNT_ID)
        acc_id = raw_acc_id if isinstance(raw_acc_id, str) and raw_acc_id.strip() else DEFAULT_ACCOUNT_ID
        acc_name = acc_id
        acct_mgr = getattr(self, "account_manager", None)
        if isinstance(acct_mgr, AccountManager):
            try:
                acc_name = acct_mgr.get_account(acc_id).name
            except Exception:
                acc_name = acc_id

        if join_mode:
            mode_str, job_type = "🤝 JOIN NHÓM", "JOIN_GROUPS"
            total_steps = len(custom_targets) if custom_targets else effective_batch
            job_name = f"Tham gia nhóm ({total_steps} nhóm)"
        elif dry_run:
            mode_str, job_type = "🔍 DRY-RUN", "DRY_RUN"
            total_steps = effective_batch
            job_name = f"Chạy thử Dry-run ({effective_batch} bài)"
        elif check_account_status:
            mode_str, job_type, total_steps = "🛡️ KIỂM TRA TÀI KHOẢN", "ACCOUNT_STATUS", 2
            job_name = "Kiểm tra Account Status & Support Inbox"
        elif check_dom:
            mode_str, job_type, total_steps = "🩺 CHECK DOM", "DOM_CHECK", 1
            job_name = "Kiểm tra cấu trúc DOM"
        else:
            mode_str, job_type = "🚀 ĐĂNG BÀI", "POST"
            total_steps = len(custom_targets) if custom_targets else effective_batch
            job_name = f"Đăng bài viết ({total_steps} nhóm)"

        if not (hasattr(self, "dispatcher") and self.dispatcher.is_running):
            self.card_status.val_label.config(text=f"🟡 RUNNING ({mode_str})")  # type: ignore

        live_links = custom_targets if custom_targets is not None else [
            self._get_group_url_from_item(item) for item in self.tree_groups.get_children() if self._get_group_url_from_item(item)
        ]

        posting_tasks = None
        if not join_mode and not check_account_status and not check_dom and has_posts and selected_draft is not None:
            plan = build_round_robin_plan(
                posts=[selected_draft],
                target_groups=live_links,
                state_manager=StateManager(str(self.history_file)),
                max_posts_per_run=effective_batch,
                cooldown_hours=0 if override_cooldown else self.config.cooldown_hours,
            )
            posting_tasks = plan.tasks

        headless_val, effective_mode = BotOrchestratorMixin._resolve_headless_settings(self)
        worker_config = dataclasses.replace(
            self.config,
            cooldown_hours=0 if override_cooldown else self.config.cooldown_hours,
            headless=headless_val,
            headless_mode=effective_mode,
        )

        job = BotOrchestratorMixin._submit_account_job(
            self,
            acc_id=acc_id,
            acc_name=acc_name,
            worker_config=worker_config,
            worker_logger=self.logger,
            mode_str=mode_str,
            job_name=job_name,
            job_type=job_type,
            total_steps=total_steps,
            dry_run=dry_run,
            batch_size=effective_batch,
            images=gui_images,
            target_links=live_links,
            post_content=post_content,
            posting_tasks=posting_tasks,
            headless_val=headless_val,
            check_dom=check_dom,
            check_account_status=check_account_status,
            join_mode=join_mode,
            join_delay_min=join_delay_min,
            join_delay_max=join_delay_max,
        )
        if job is not None:
            self.logger.info("📋 Đã nạp tác vụ '%s' (#%s) vào Task Manager.", job_name, job.job_id)

    def _get_selected_account_ids(self) -> List[str]:
        """Returns ordered list of account IDs highlighted in the dashboard multi-account table."""
        if not hasattr(self, "tree_accounts"):
            return []
        ids: List[str] = []
        for item in self.tree_accounts.selection():
            vals = self.tree_accounts.item(item, "values")
            if vals:
                acc_id = str(vals[0]).strip()
                if acc_id and acc_id not in ids:
                    ids.append(acc_id)
        return ids

    def _launch_selected_accounts(self):
        """Launches posting jobs in parallel for all accounts selected in the Dashboard table."""
        selected_ids = self._get_selected_account_ids()
        if not selected_ids:
            messagebox.showinfo(
                "Chưa Chọn Tài Khoản",
                "Vui lòng chọn ít nhất một tài khoản trong bảng Đa Tài Khoản trước khi bấm Chạy.",
            )
            return
        self._launch_accounts_batch(selected_ids)

    def _launch_all_accounts(self):
        """Launches posting jobs in parallel for all enabled accounts."""
        acct_mgr = getattr(self, "account_manager", None)
        if not isinstance(acct_mgr, AccountManager):
            self._launch_worker(dry_run=False, check_dom=False)
            return
        enabled_ids = [acc.id for acc in acct_mgr.list_accounts() if acc.enabled]
        if not enabled_ids:
            messagebox.showwarning("Không Có Tài Khoản", "Không có tài khoản nào đang được bật để chạy.")
            return
        self._launch_accounts_batch(enabled_ids)

    def _toggle_pause_selected_accounts(self):
        """Toggles pause/resume for selected accounts (or the active account if none selected)."""
        if not hasattr(self, "dispatcher"):
            return
        target_ids = self._get_selected_account_ids()
        if not target_ids:
            active_id = getattr(self, "active_account_id", DEFAULT_ACCOUNT_ID)
            if isinstance(active_id, str) and self.dispatcher.is_account_running(active_id):
                target_ids = [active_id]
        if not target_ids:
            messagebox.showinfo("Chưa Chọn Tài Khoản", "Vui lòng chọn tài khoản đang chạy để tạm dừng hoặc tiếp tục.")
            return

        changed_any = False
        for acc_id in target_ids:
            acc_jobs = self.dispatcher.get_jobs(account_id=acc_id)
            if any(j.status == JobStatus.PAUSED for j in acc_jobs):
                changed_any |= self.dispatcher.resume_account(acc_id)
            elif any(j.status in (JobStatus.RUNNING, JobStatus.QUEUED) for j in acc_jobs):
                changed_any |= self.dispatcher.pause_account(acc_id)

        if not changed_any:
            messagebox.showinfo("Không Có Tác Vụ", "Các tài khoản đã chọn hiện không có tác vụ nào đang chạy.")
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()
        if hasattr(self, "_refresh_task_manager_ui"):
            self._refresh_task_manager_ui()

    def _stop_selected_accounts(self):
        """Cancels active/queued jobs only for the selected accounts without stopping other accounts."""
        target_ids = self._get_selected_account_ids()
        if not target_ids:
            messagebox.showinfo("Chưa Chọn Tài Khoản", "Vui lòng chọn ít nhất một tài khoản để dừng.")
            return

        stopped_any = False
        for acc_id in target_ids:
            if isinstance(getattr(self, "account_stop_events", None), dict) and acc_id in self.account_stop_events:
                self.account_stop_events[acc_id].set()
            if hasattr(self, "dispatcher"):
                stopped_any |= self.dispatcher.cancel_account(acc_id)

        if not stopped_any:
            messagebox.showinfo("Không Có Tác Vụ", "Các tài khoản đã chọn hiện không có tác vụ nào đang chạy.")
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()
        if hasattr(self, "_refresh_task_manager_ui"):
            self._refresh_task_manager_ui()

    def _launch_accounts_batch(
        self,
        account_ids: List[str],
        dry_run: bool = False,
        batch_size: Optional[int] = None,
    ):
        """Dispatches independent per-account posting jobs onto parallel JobDispatcher lanes."""
        acct_mgr = getattr(self, "account_manager", None)
        if not isinstance(acct_mgr, AccountManager):
            self._launch_worker(dry_run=dry_run, check_dom=False, batch_size=batch_size)
            return

        unique_ids = list(dict.fromkeys(aid.strip() for aid in account_ids if isinstance(aid, str) and aid.strip()))
        if not unique_ids:
            return

        headless_val, effective_mode = BotOrchestratorMixin._resolve_headless_settings(self)
        launched: List[str] = []
        skipped: List[str] = []

        for acc_id in unique_ids:
            try:
                acc = acct_mgr.get_account(acc_id)
                acc_cfg = acct_mgr.resolve_bot_config(
                    acc.id,
                    validate_credentials=not dry_run,
                    headless=headless_val,
                    headless_mode=effective_mode,
                )
            except Exception as err:
                skipped.append(f"{acc_id}: cấu hình lỗi ({err})")
                continue

            if acc.id == getattr(self, "active_account_id", DEFAULT_ACCOUNT_ID):
                self._sync_active_draft_from_controls()
                acc_posts = list(getattr(self, "posts", []) or [])
                acc_links = [
                    self._get_group_url_from_item(item)
                    for item in self.tree_groups.get_children()
                    if self._get_group_url_from_item(item)
                ] if hasattr(self, "tree_groups") else []
                if not acc_links and acc.links_file.is_file():
                    acc_links = [g["url"] for g in load_group_targets(str(acc.links_file)) if g.get("url")]
            else:
                acc_posts = load_posts_collection(acc.posts_file) if acc.posts_file.is_file() else []
                acc_links = [
                    g["url"] for g in load_group_targets(str(acc.links_file)) if g.get("url")
                ] if acc.links_file.is_file() else []

            selected_draft = next((p for p in acc_posts if p.is_selected), None) if acc_posts else None
            if acc_posts:
                if selected_draft is None:
                    skipped.append(f"{acc.name} ({acc.id}): chưa tích chọn bài đăng")
                    continue
                if not (selected_draft.content.strip() or selected_draft.images):
                    skipped.append(f"{acc.name} ({acc.id}): bài viết đã chọn đang trống")
                    continue

            effective_batch = batch_size or acc_cfg.max_posts_per_run
            posting_tasks = None
            post_content = selected_draft.content if selected_draft is not None else None
            gui_images = list(selected_draft.images) if selected_draft is not None else None

            if selected_draft is not None:
                plan = build_round_robin_plan(
                    posts=[selected_draft],
                    target_groups=acc_links,
                    state_manager=StateManager(str(acc.history_file)),
                    max_posts_per_run=effective_batch,
                    cooldown_hours=acc_cfg.cooldown_hours,
                )
                posting_tasks = plan.tasks

            BotOrchestratorMixin._submit_account_job(
                self,
                acc_id=acc.id,
                acc_name=acc.name,
                worker_config=acc_cfg,
                worker_logger=get_account_logger(acc.id, log_file=acc_cfg.logs_dir / "bot.log"),
                mode_str="🔍 DRY-RUN" if dry_run else "🚀 ĐĂNG BÀI",
                job_name=f"{'Chạy thử' if dry_run else 'Đăng bài'} ({acc.name})",
                job_type="DRY_RUN" if dry_run else "POST",
                total_steps=max(len(posting_tasks) if posting_tasks else len(acc_links), 1),
                dry_run=dry_run,
                batch_size=effective_batch,
                images=gui_images,
                target_links=acc_links,
                post_content=post_content,
                posting_tasks=posting_tasks,
                headless_val=headless_val,
                track_run_state=True,
            )
            launched.append(acc.id)
            self.logger.info("🚀 Đã khởi chạy lane song song cho tài khoản [%s] (%s) - Port %d.", acc.id, acc.name, acc_cfg.debug_port)

        if skipped:
            self.logger.warning("⚠️ Bỏ qua %d tài khoản khi chạy hàng loạt: %s", len(skipped), "; ".join(skipped))
            if not launched:
                messagebox.showwarning(
                    "Không Thể Khởi Chạy",
                    "Không có tài khoản nào đủ điều kiện chạy:\n• " + "\n• ".join(skipped),
                )
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()

    def _stop_bot_flow(self):
        """Signals stop request to the worker thread and all dispatcher tasks."""
        self.logger.warning("🛑 Người dùng nhấn DỪNG KHẨN CẤP trên Desktop GUI.")
        self.stop_event.set()
        if isinstance(getattr(self, "account_stop_events", None), dict):
            for ev in self.account_stop_events.values():
                ev.set()
        if hasattr(self, "dispatcher"):
            self.dispatcher.cancel_all()
        self.btn_stop.configure(state="disabled")
        self.card_status.val_label.config(text="🛑 ĐANG DỪNG KHẨN CẤP...")  # type: ignore

    def _on_bot_event(self, event_type: str, data: Dict[str, Any]):
        """Callback handling granular bot events (called from worker thread)."""
        if event_type == "post_result":
            idx = data.get("index", 1)
            total = data.get("total", 1)
            pct = int((idx / max(total, 1)) * 100)
            self._ui_call(lambda: self._update_progress_ui(idx, total, pct))
            self._ui_call(self._refresh_history_tab)

        elif event_type == "circuit_breaker":
            self._ui_call(lambda: self.card_circuit.val_label.config(text="🚨 KÍCH HOẠT (TRIPPED)"))  # type: ignore

        elif event_type == "login_action_required":
            self._ui_call(lambda: self.card_status.val_label.config(text="🔑 CHỜ 2FA / CAPTCHA"))  # type: ignore

    def _update_progress_ui(self, current: int, total: int, pct: int):
        """Thread-safe progress updates."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        self.progress_bar["value"] = pct
        self.card_progress.val_label.config(text=f"{current} / {total} ({pct}%)")  # type: ignore

    def _on_bot_completed(self, results: List[Dict[str, Any]]):
        """Callback when worker thread completes."""
        self._ui_call(lambda: self._reset_ui_after_run(results))

    def _reset_ui_after_run(self, results: List[Dict[str, Any]]):
        """Restores controls and updates metrics."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        is_dispatcher_busy = hasattr(self, "dispatcher") and self.dispatcher.is_running
        if not is_dispatcher_busy:
            self.btn_start.configure(state="normal")
            self.btn_login.configure(state="normal")
            self.btn_logout.configure(state="normal")
            self.btn_dryrun.configure(state="normal")
            self.btn_canary.configure(state="normal")
            if hasattr(self, "btn_account_status"):
                self.btn_account_status.configure(state="normal")
            self._set_scan_buttons_state("normal")
            self.btn_stop.configure(state="disabled")

            if self.stop_event.is_set():
                self.card_status.val_label.config(text="🛑 ĐÃ DỪNG")  # type: ignore
            else:
                self.card_status.val_label.config(text="🟢 IDLE")  # type: ignore
        else:
            self.btn_stop.configure(state="normal")
            self.card_status.val_label.config(text="🟡 ĐANG CHẠY HÀNG ĐỢI...")  # type: ignore

        dur_str = getattr(self.worker_thread, "duration_str", "—") if self.worker_thread else "—"

        self._refresh_kpi_cards()
        self._load_groups_and_posts()  # Refresh cooldown statuses in Tab 3
        self._refresh_history_tab()  # Refresh Recent Results Tab
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()

        # Count results
        success_cnt = sum(1 for r in results if r.get("status") in ("SUCCESS", "JOINED", "ALREADY_JOINED", "JOINED_SUCCESS"))
        pending_cnt = sum(1 for r in results if r.get("status") in ("PENDING_APPROVAL", "REQUESTED", "JOIN_REQUEST_SENT"))
        failed_cnt = len(results) - success_cnt - pending_cnt

        self.logger.info(
            "🏁 Phiên làm việc đã kết thúc. Thời gian hoàn thành: %s. Tổng kết quả: %d mục (Thành công: %d, Chờ duyệt: %d, Thất bại: %d).",
            dur_str, len(results), success_cnt, pending_cnt, max(0, failed_cnt)
        )

        is_dom_check = len(results) == 1 and results[0].get("status") == "CHECK_DOM"
        is_account_check = len(results) == 1 and results[0].get("status") == "ACCOUNT_STATUS"
        if is_account_check:
            if self.stop_event.is_set():
                messagebox.showwarning("Phiên Đã Dừng", "🛑 Đã dừng kiểm tra trạng thái tài khoản.")
            else:
                messagebox.showinfo(
                    "Trạng Thái Tài Khoản Facebook",
                    results[0].get("details", "Đã hoàn tất kiểm tra Account Status & Support Inbox."),
                )
        elif results and not is_dom_check:
            if self.stop_event.is_set():
                messagebox.showwarning(
                    "Phiên Đã Dừng",
                    f"🛑 Đã dừng phiên làm việc theo yêu cầu khẩn cấp.\n\n"
                    f"⏱ Thời gian thực hiện: {dur_str}\n"
                    f"• Đã xử lý: {len(results)} nhóm (Thành công: {success_cnt}, Chờ duyệt: {pending_cnt}, Thất bại: {max(0, failed_cnt)})\n\n"
                    f"👉 Chi tiết đã được cập nhật tại Tab '📋 Tổng Kết Theo Lần Đăng'."
                )
            else:
                messagebox.showinfo(
                    "Hoàn Thành Công Việc",
                    f"🎉 ĐÃ HOÀN THÀNH CÔNG VIỆC!\n\n"
                    f"⏱ Thời gian hoàn thành: {dur_str}\n\n"
                    f"📊 Kết quả phiên làm việc:\n"
                    f"• Tổng số nhóm đã xử lý: {len(results)}\n"
                    f"• ✅ Thành công: {success_cnt}\n"
                    f"• ⏳ Chờ duyệt: {pending_cnt}\n"
                    f"• ❌ Thất bại: {max(0, failed_cnt)}\n\n"
                    f"👉 Chi tiết từng nhóm đã được cập nhật tại Tab '📋 Tổng Kết Theo Lần Đăng'."
                )
