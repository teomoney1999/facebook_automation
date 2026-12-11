"""
Live Dashboard, KPI Cards, Task Manager panel, and Colored Console tab mixin.
"""

from __future__ import annotations

import queue
import sys

from gui.tk_compat import ScrolledText, tk, ttk
from services.job_dispatcher import JobItem, JobStatus
from services.state_manager import StateManager


class DashboardTabMixin:
    """Mixin implementing Tab 1: Live Dashboard, Task Manager & Colored Log Console."""

    def _build_tab_dashboard(self):
        """Constructs Dashboard & Real-Time Console."""
        dash = ttk.Frame(self.tab_dashboard, padding=10)
        dash.pack(fill="both", expand=True)

        # 1. KPI Cards Row
        kpi_frame = ttk.Frame(dash)
        kpi_frame.pack(fill="x", pady=(0, 10))

        self.card_status = self._create_kpi_card(kpi_frame, "TRẠNG THÁI BOT", "🟢 IDLE", "#e1f5fe")
        self.card_progress = self._create_kpi_card(kpi_frame, "TIẾN ĐỘ PHIÊN", "0 / 0", "#e8f5e9")
        self.card_cooldown = self._create_kpi_card(kpi_frame, "ĐANG COOLDOWN 24H", "0 nhóm", "#fff3e0")
        self.card_circuit = self._create_kpi_card(kpi_frame, "CIRCUIT BREAKER", "🟢 BÌNH THƯỜNG", "#f3e5f5")

        self.card_status.pack(side="left", fill="both", expand=True, padx=4)
        self.card_progress.pack(side="left", fill="both", expand=True, padx=4)
        self.card_cooldown.pack(side="left", fill="both", expand=True, padx=4)
        self.card_circuit.pack(side="left", fill="both", expand=True, padx=4)

        # 2. Controls & Actions Rows
        ctrl_frame = ttk.Frame(dash, padding=5)
        ctrl_frame.pack(fill="x", pady=(0, 10))

        # Row 1: Primary Execution Controls
        ctrl_row1 = ttk.Frame(ctrl_frame)
        ctrl_row1.pack(fill="x", pady=(0, 5))

        self.btn_start = ttk.Button(ctrl_row1, text="▶️ BẮT ĐẦU CHẠY", style="Action.TButton", command=self._start_bot_flow)
        self.btn_start.pack(side="left", padx=5)

        self.btn_dryrun = ttk.Button(ctrl_row1, text="🔍 CHẠY THỬ (DRY-RUN)", command=self._start_dry_run_flow)
        self.btn_dryrun.pack(side="left", padx=5)

        self.btn_canary = ttk.Button(ctrl_row1, text="🩺 KIỂM TRA DOM", command=self._start_dom_check_flow)
        self.btn_canary.pack(side="left", padx=5)

        self.btn_account_status = ttk.Button(
            ctrl_row1,
            text="🛡️ KIỂM TRA TÀI KHOẢN",
            command=self._start_account_status_flow,
        )
        self.btn_account_status.pack(side="left", padx=5)

        self.btn_stop = ttk.Button(ctrl_row1, text="🛑 DỪNG KHẨN CẤP", style="Danger.TButton", state="disabled", command=self._stop_bot_flow)
        self.btn_stop.pack(side="right", padx=5)

        self.btn_hide_bg = ttk.Button(ctrl_row1, text="🕶️ ẨN XUỐNG NỀN", command=self._hide_to_background)
        self.btn_hide_bg.pack(side="right", padx=5)

        # Row 2: Account & Settings Controls
        ctrl_row2 = ttk.Frame(ctrl_frame)
        ctrl_row2.pack(fill="x")

        self.btn_login = ttk.Button(ctrl_row2, text="🔑 ĐĂNG NHẬP FACEBOOK", command=self._start_login_flow)
        self.btn_login.pack(side="left", padx=5)

        self.btn_logout = ttk.Button(ctrl_row2, text="🚪 ĐĂNG XUẤT", command=self._start_logout_flow)
        self.btn_logout.pack(side="left", padx=5)

        # Batch override spinbox
        ttk.Label(ctrl_row2, text="Batch Limit:").pack(side="left", padx=(15, 2))
        self.spn_batch = ttk.Spinbox(ctrl_row2, from_=1, to=100, width=5)
        self.spn_batch.set(self.config.max_posts_per_run)
        self.spn_batch.pack(side="left")

        # Headless mode toggle
        self.chk_headless = ttk.Checkbutton(
            ctrl_row2,
            text="Ẩn Chrome",
            variable=self.var_headless,
        )
        self.chk_headless.pack(side="left", padx=(10, 5))

        # 3. Progress Bar
        self.progress_bar = ttk.Progressbar(dash, orient="horizontal", mode="determinate")
        self.progress_bar.pack(fill="x", pady=(0, 8))

        # 3.2. Multi-Account Control Panel (Cách B - gọn ngay trong Live Dashboard)
        self.multi_account_frame = ttk.LabelFrame(
            dash, text="👥 ĐIỀU KHIỂN ĐA TÀI KHOẢN (MỖI NGƯỜI DÙNG = 1 CHROME ĐỘC LẬP)", padding=(8, 5)
        )
        self.multi_account_frame.pack(fill="x", pady=(0, 8))
        self._setup_multi_account_panel(self.multi_account_frame)

        # 3.5. Task Manager Bar / Panel (Quản lý các công việc đang chạy song song/hàng đợi)
        self.task_manager_frame = ttk.LabelFrame(
            dash, text="⚡ BẢNG QUẢN LÝ CÔNG VIỆC (TASK MANAGER)", padding=(10, 6)
        )
        self.task_manager_frame.pack(fill="x", pady=(0, 8))
        self._setup_task_manager_panel(self.task_manager_frame)

        # 4. Live Console Frame
        console_hdr = ttk.Frame(dash)
        console_hdr.pack(fill="x")
        ttk.Label(console_hdr, text="Nhật Ký Hoạt Động Trực Tiếp (Live Console)", style="Header.TLabel").pack(side="left")
        ttk.Button(console_hdr, text="🧹 Xóa Log", command=self._clear_console).pack(side="right")

        self.console_text = ScrolledText(
            dash,
            bg="#1e1e1e",
            fg="#d4d4d4",
            insertbackground="white",
            font=("Menlo", 9) if sys.platform == "darwin" else ("Consolas", 9),
            height=14,
            wrap="word",
        )
        self.console_text.pack(fill="both", expand=True, pady=(5, 0))

        # Color Tags Mapping
        self.console_text.tag_config("INFO", foreground="#4ec9b0")
        self.console_text.tag_config("WARNING", foreground="#ce9178")
        self.console_text.tag_config("ERROR", foreground="#f44747")
        self.console_text.tag_config("CRITICAL", foreground="#ff5555", font=("Menlo", 9, "bold"))
        self.console_text.tag_config("DEBUG", foreground="#808080")

        self._refresh_kpi_cards()

    def _create_kpi_card(self, parent, title: str, initial_val: str, bg_color: str) -> tk.Frame:
        """Constructs an individual KPI visual card."""
        f = tk.Frame(parent, bg=bg_color, relief="solid", bd=1, padx=10, pady=8)
        lbl_title = tk.Label(f, text=title, font=("Arial", 8, "bold"), bg=bg_color, fg="#555555")
        lbl_title.pack(anchor="w")
        lbl_val = tk.Label(f, text=initial_val, font=("Arial", 14, "bold"), bg=bg_color, fg="#111111")
        lbl_val.pack(anchor="w", pady=(4, 0))
        f.val_label = lbl_val  # type: ignore
        return f

    def _refresh_kpi_cards(self):
        """Updates KPI numbers from StateManager."""
        try:
            state_mgr = StateManager(str(self.history_file))
            summary = state_mgr.get_summary(self.config.cooldown_hours)
            active_cd = summary.get("active_cooldown_count", 0)
            self.card_cooldown.val_label.config(text=f"{active_cd} nhóm")  # type: ignore
        except Exception:
            pass

    def _setup_multi_account_panel(self, parent: ttk.LabelFrame):
        """Builds compact multi-user parallel control table inside Live Dashboard."""
        tree_wrap = ttk.Frame(parent)
        tree_wrap.pack(fill="x", expand=True)

        scroll_y = ttk.Scrollbar(tree_wrap, orient="vertical")
        scroll_y.pack(side="right", fill="y")

        self.tree_accounts = ttk.Treeview(
            tree_wrap,
            columns=("id", "name", "email", "port", "status", "progress", "summary"),
            show="headings",
            selectmode="extended",
            height=4,
            yscrollcommand=scroll_y.set,
        )
        scroll_y.config(command=self.tree_accounts.yview)

        self.tree_accounts.heading("id", text="ID")
        self.tree_accounts.heading("name", text="Người Dùng")
        self.tree_accounts.heading("email", text="Email / SĐT")
        self.tree_accounts.heading("port", text="Port")
        self.tree_accounts.heading("status", text="Trạng Thái")
        self.tree_accounts.heading("progress", text="Tiến Độ")
        self.tree_accounts.heading("summary", text="Bài / Nhóm")

        self.tree_accounts.column("id", width=95)
        self.tree_accounts.column("name", width=150)
        self.tree_accounts.column("email", width=165)
        self.tree_accounts.column("port", width=55, anchor="center")
        self.tree_accounts.column("status", width=125, anchor="center")
        self.tree_accounts.column("progress", width=95, anchor="center")
        self.tree_accounts.column("summary", width=130, anchor="center")
        self.tree_accounts.pack(fill="x", expand=True)

        self.tree_accounts.bind("<Double-1>", self._on_account_row_double_click)

        ctrl_row = ttk.Frame(parent)
        ctrl_row.pack(fill="x", pady=(5, 0))

        self.btn_run_selected_accounts = ttk.Button(
            ctrl_row,
            text="▶️ Chạy Đã Chọn",
            style="Action.TButton",
            command=self._launch_selected_accounts,
        )
        self.btn_run_selected_accounts.pack(side="left", padx=(0, 4))

        self.btn_run_all_accounts = ttk.Button(
            ctrl_row,
            text="🚀 Chạy Tất Cả",
            style="Action.TButton",
            command=self._launch_all_accounts,
        )
        self.btn_run_all_accounts.pack(side="left", padx=4)

        self.btn_pause_account = ttk.Button(
            ctrl_row,
            text="⏸️ Tạm Dừng / Tiếp",
            command=self._toggle_pause_selected_accounts,
        )
        self.btn_pause_account.pack(side="left", padx=4)

        self.btn_stop_account = ttk.Button(
            ctrl_row,
            text="🛑 Dừng Tài Khoản",
            style="Danger.TButton",
            command=self._stop_selected_accounts,
        )
        self.btn_stop_account.pack(side="left", padx=4)

        ttk.Button(
            ctrl_row,
            text="🔄 Làm Mới",
            command=self._refresh_accounts_panel,
        ).pack(side="right")

        self._refresh_accounts_panel()

    def _on_account_row_double_click(self, event=None):
        """Double-clicking a user row switches active workspace to that user."""
        if not hasattr(self, "tree_accounts"):
            return
        sel = self.tree_accounts.selection()
        if not sel:
            return
        vals = self.tree_accounts.item(sel[0], "values")
        if vals and hasattr(self, "_switch_active_account"):
            self._switch_active_account(str(vals[0]))

    def _refresh_accounts_panel(self):
        """Refreshes the multi-user table with live job status and workspace stats."""
        if not hasattr(self, "tree_accounts") or not self.tree_accounts.winfo_exists():
            return
        acct_mgr = getattr(self, "account_manager", None)
        if acct_mgr is None or not hasattr(acct_mgr, "list_accounts"):
            return

        selected_ids = set()
        for item in self.tree_accounts.selection():
            vals = self.tree_accounts.item(item, "values")
            if vals:
                selected_ids.add(str(vals[0]))

        self.tree_accounts.delete(*self.tree_accounts.get_children())
        jobs = self.dispatcher.get_jobs() if hasattr(self, "dispatcher") else []
        run_states = getattr(self, "account_run_states", {})

        for acc in acct_mgr.list_accounts():
            summary = acct_mgr.get_account_summary(acc.id)
            acc_jobs = [j for j in jobs if j.account_id == acc.id]
            active_job = next(
                (j for j in reversed(acc_jobs) if j.status in (JobStatus.RUNNING, JobStatus.PAUSED, JobStatus.QUEUED)),
                None,
            )

            prog_str = "—"
            if active_job is not None:
                if active_job.status == JobStatus.PAUSED:
                    st_str = "⏸️ Tạm dừng"
                elif active_job.status == JobStatus.QUEUED:
                    st_str = "⏳ Hàng đợi"
                else:
                    st_str = "🟡 Đang chạy"
                prog_str = f"{active_job.current_step}/{active_job.total_steps} ({int(active_job.progress)}%)"
            elif summary["is_blocked"]:
                st_str = f"🚫 Khóa ({summary['blocked_remaining_hours']}h)"
            elif not acc.enabled:
                st_str = "⚪ Đã tắt"
            elif not summary["has_credentials"]:
                st_str = "⚠️ Thiếu Email/MK"
            elif not summary["has_session"]:
                st_str = "🔑 Chưa ĐN"
            else:
                st_str = "🟢 Sẵn sàng"

            if acc.id in run_states and active_job is None:
                last_info = run_states[acc.id]
                if last_info.get("progress_text"):
                    prog_str = last_info["progress_text"]

            email_disp = summary["email"] or "—"
            summary_str = f"{summary['selected_posts_count']} bài · {summary['groups_count']} nhóm"
            name_disp = f"★ {acc.name}" if acc.id == getattr(self, "active_account_id", "default") else acc.name

            iid = self.tree_accounts.insert(
                "",
                "end",
                values=(acc.id, name_disp, email_disp, acc.debug_port, st_str, prog_str, summary_str),
            )
            if acc.id in selected_ids:
                self.tree_accounts.selection_add(iid)

    def _clear_console(self):
        """Clears text area."""
        self.console_text.delete("1.0", tk.END)

    def _setup_task_manager_panel(self, parent: ttk.LabelFrame):
        """Builds the Task Manager bar displaying active/queued jobs with individual cancel buttons."""
        top_row = ttk.Frame(parent)
        top_row.pack(fill="x", pady=(0, 4))

        self.lbl_tm_summary = ttk.Label(
            top_row, text="Chưa có tác vụ nào trong hàng đợi.", font=("Arial", 9, "bold")
        )
        self.lbl_tm_summary.pack(side="left")

        ttk.Button(
            top_row, text="🧹 Dọn Dẹp Đã Xong", command=self._clear_finished_dispatcher_jobs
        ).pack(side="right", padx=(5, 0))

        ttk.Button(
            top_row, text="🛑 Dừng Tất Cả", style="Danger.TButton", command=self._stop_bot_flow
        ).pack(side="right")

        # Container for job cards
        self.tm_items_container = ttk.Frame(parent)
        self.tm_items_container.pack(fill="x", expand=True)

        self._refresh_task_manager_ui()

    def _clear_finished_dispatcher_jobs(self):
        """Cleans up completed/cancelled/failed jobs from dispatcher and refreshes UI."""
        if hasattr(self, "dispatcher"):
            self.dispatcher.clear_completed()
            self._refresh_task_manager_ui()

    def _on_dispatcher_job_update(self, job: JobItem):
        """Callback invoked whenever any job in dispatcher updates its state."""
        self._refresh_task_manager_ui()
        self._refresh_accounts_panel()

    def _refresh_task_manager_ui(self):
        """Renders live job items in the Task Manager Panel."""
        if not hasattr(self, "tm_items_container") or not self.tm_items_container.winfo_exists():
            return

        for child in self.tm_items_container.winfo_children():
            child.destroy()

        jobs = self.dispatcher.get_jobs() if hasattr(self, "dispatcher") else []
        running_cnt = sum(1 for j in jobs if j.status == JobStatus.RUNNING)
        paused_cnt = sum(1 for j in jobs if j.status == JobStatus.PAUSED)
        queued_cnt = sum(1 for j in jobs if j.status == JobStatus.QUEUED)
        done_cnt = sum(1 for j in jobs if j.status in (JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED))

        if not jobs:
            self.lbl_tm_summary.config(text="Chưa có tác vụ nào trong hàng đợi.")
            empty_lbl = ttk.Label(
                self.tm_items_container,
                text="ℹ️ Bạn có thể bấm 'BẮT ĐẦU CHẠY', 'CHẠY THỬ' hoặc 'Chạy Đã Chọn' để chạy song song nhiều tài khoản.",
                foreground="#888888",
            )
            empty_lbl.pack(anchor="w", pady=4)
            return

        self.lbl_tm_summary.config(
            text=f"Đang chạy: {running_cnt} | Tạm dừng: {paused_cnt} | Hàng đợi: {queued_cnt} | Hoàn tất: {done_cnt}"
        )

        for job in jobs[-6:]:
            row = ttk.Frame(self.tm_items_container)
            row.pack(fill="x", pady=2)

            status_color = "#4ec9b0"
            if job.status == JobStatus.RUNNING:
                status_text = "[ĐANG CHẠY]"
                status_color = "#32a852"
            elif job.status == JobStatus.PAUSED:
                status_text = "[TẠM DỪNG]"
                status_color = "#0d6efd"
            elif job.status == JobStatus.QUEUED:
                status_text = "[HÀNG ĐỢI]"
                status_color = "#e6a100"
            elif job.status == JobStatus.COMPLETED:
                status_text = "[HOÀN TẤT]"
                status_color = "#1877f2"
            elif job.status == JobStatus.CANCELLED:
                status_text = "[ĐÃ HỦY]"
                status_color = "#888888"
            else:
                status_text = "[LỖI]"
                status_color = "#d9534f"

            lbl_st = tk.Label(row, text=status_text, fg=status_color, font=("Arial", 9, "bold"), width=12, anchor="w")
            lbl_st.pack(side="left")

            acc_tag = f"[{job.account_id}] " if getattr(job, "account_id", None) else ""
            lbl_nm = ttk.Label(row, text=f"{acc_tag}{job.name} ({job.current_step}/{job.total_steps})", font=("Arial", 9, "bold"), width=32)
            lbl_nm.pack(side="left", padx=5)

            pbar = ttk.Progressbar(row, orient="horizontal", mode="determinate", length=110)
            pbar["value"] = job.progress
            pbar.pack(side="left", padx=5)

            lbl_pct = ttk.Label(row, text=f"{int(job.progress)}%", width=5)
            lbl_pct.pack(side="left")

            details_str = job.details
            if len(details_str) > 30:
                details_str = details_str[:27] + "..."
            lbl_det = ttk.Label(row, text=details_str, foreground="#666666", width=26)
            lbl_det.pack(side="left", padx=5)

            if job.status in (JobStatus.RUNNING, JobStatus.PAUSED, JobStatus.QUEUED):
                btn_cancel = ttk.Button(
                    row,
                    text="🛑 Dừng",
                    width=7,
                    command=lambda jid=job.job_id: self.dispatcher.cancel_job(jid),
                )
                btn_cancel.pack(side="right", padx=2)
                if job.status == JobStatus.PAUSED:
                    btn_pause = ttk.Button(
                        row,
                        text="▶️ Tiếp",
                        width=7,
                        command=lambda jid=job.job_id: self.dispatcher.resume_job(jid),
                    )
                else:
                    btn_pause = ttk.Button(
                        row,
                        text="⏸️ Tạm",
                        width=7,
                        command=lambda jid=job.job_id: self.dispatcher.pause_job(jid),
                    )
                btn_pause.pack(side="right", padx=2)
            else:
                lbl_dur = ttk.Label(row, text=job.duration_str, foreground="#888888")
                lbl_dur.pack(side="right", padx=4)

    def _process_log_queue(self):
        """Pulls log items from queue and writes them to ScrolledText with formatting."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        try:
            if not self.winfo_exists() or not self.console_text.winfo_exists():
                return
        except Exception:
            return
        while not self.log_queue.empty():
            try:
                levelname, msg = self.log_queue.get_nowait()
                tag = levelname if levelname in ("INFO", "WARNING", "ERROR", "CRITICAL", "DEBUG") else "INFO"
                self.console_text.insert(tk.END, msg + "\n", tag)
                self.console_text.see(tk.END)
            except queue.Empty:
                break
        if hasattr(self, "_schedule_after"):
            self._schedule_after(100, self._process_log_queue)
        else:
            self.after(100, self._process_log_queue)
