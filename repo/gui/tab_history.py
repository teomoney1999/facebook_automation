"""
History & Per-Session Summary tab mixin.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Tuple
import webbrowser

from gui.tk_compat import messagebox, tk, ttk
from helpers.common_helpers import format_duration, load_from_file
from services.state_manager import StateManager


class HistoryTabMixin:
    """Mixin implementing Tab: Recent Posting History & Per-Session Summary."""

    def _build_tab_history(self):
        """Constructs Recent Posting History tab with Per-Session Summary."""
        frame = ttk.Frame(self.tab_history, padding=12)
        frame.pack(fill="both", expand=True)

        # Header Frame
        hdr_frame = ttk.Frame(frame)
        hdr_frame.pack(fill="x", pady=(0, 10))

        ttk.Label(hdr_frame, text="📋 Tổng Kết Theo Lần Đăng", style="Header.TLabel").pack(side="left")
        self.lbl_history_stats = ttk.Label(hdr_frame, text="Tổng: 0 | Thành công: 0 | Chờ duyệt: 0 | Thất bại: 0", font=("Arial", 10, "bold"))
        self.lbl_history_stats.pack(side="right")

        # Action Toolbar Row 1: Account Filter, Session Selector & Result Filter
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 4))

        ttk.Label(toolbar, text="Tài khoản:", font=("Arial", 9, "bold")).pack(side="left", padx=(0, 4))
        self.cbo_history_account = ttk.Combobox(toolbar, state="readonly", width=20)
        self.cbo_history_account.set("👤 Tài khoản hiện tại")
        self.cbo_history_account.pack(side="left", padx=(0, 8))
        self.cbo_history_account.bind("<<ComboboxSelected>>", lambda e: self._refresh_history_tab())

        ttk.Label(toolbar, text="Chọn Lần Đăng:", font=("Arial", 9, "bold")).pack(side="left", padx=(0, 5))
        self.cbo_history_sessions = ttk.Combobox(toolbar, state="readonly", width=30)
        self.cbo_history_sessions.pack(side="left", padx=(0, 8))
        self.cbo_history_sessions.bind("<<ComboboxSelected>>", self._on_history_session_changed)

        ttk.Label(toolbar, text="Lọc Kết Quả:", font=("Arial", 9, "bold")).pack(side="left", padx=(4, 4))
        self.cbo_history_filter = ttk.Combobox(
            toolbar,
            state="readonly",
            width=18,
            values=["🌐 Tất Cả Kết Quả", "❌ Chỉ Nhóm Bị Lỗi", "✅ Thành Công", "⏳ Chờ Duyệt"],
        )
        self.cbo_history_filter.set("🌐 Tất Cả Kết Quả")
        self.cbo_history_filter.pack(side="left", padx=(0, 8))
        self.cbo_history_filter.bind("<<ComboboxSelected>>", self._on_history_session_changed)

        ttk.Button(toolbar, text="🔄 Làm Mới", command=self._refresh_history_tab).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text="🧹 Xóa Lịch Sử", command=self._clear_history_data).pack(side="right")

        # Action Toolbar Row 2: Failed Group Actions & Quick Tools
        toolbar2 = ttk.Frame(frame)
        toolbar2.pack(fill="x", pady=(0, 8))

        self.btn_retry_failed = ttk.Button(
            toolbar2,
            text="🚀 Đăng Lại Nhóm Lỗi (0)",
            style="Action.TButton",
            command=self._retry_failed_groups,
            state="disabled",
        )
        self.btn_retry_failed.pack(side="left", padx=(0, 6))

        self.btn_copy_failed = ttk.Button(
            toolbar2,
            text="📋 Sao Chép Link Lỗi",
            command=self._copy_failed_group_links,
            state="disabled",
        )
        self.btn_copy_failed.pack(side="left", padx=(0, 6))

        self.btn_view_error_img = ttk.Button(
            toolbar2,
            text="📷 Xem Ảnh Chụp Lỗi",
            command=self._view_error_screenshot,
        )
        self.btn_view_error_img.pack(side="left", padx=(0, 6))

        ttk.Button(toolbar2, text="🌐 Mở Link Nhóm", command=self._open_history_group_url).pack(side="left", padx=(0, 6))

        # Prominent Summary Card for Selected Session
        self.frame_session_card = tk.Frame(frame, bg="#e8f5e9", relief="solid", bd=1, padx=12, pady=8)
        self.frame_session_card.pack(fill="x", pady=(0, 8))

        card_top = tk.Frame(self.frame_session_card, bg="#e8f5e9")
        card_top.pack(fill="x")
        self.lbl_session_title = tk.Label(card_top, text="🏁 Lần Đăng: Chưa có dữ liệu", font=("Arial", 11, "bold"), bg="#e8f5e9", fg="#1b5e20")
        self.lbl_session_title.pack(side="left")
        self.lbl_session_duration = tk.Label(card_top, text="⏱ Thời gian hoàn thành: —", font=("Arial", 10, "bold"), bg="#e8f5e9", fg="#0d47a1")
        self.lbl_session_duration.pack(side="right")

        card_bot = tk.Frame(self.frame_session_card, bg="#e8f5e9")
        card_bot.pack(fill="x", pady=(4, 0))
        self.lbl_session_stats = tk.Label(card_bot, text="Tổng: 0 nhóm | ✅ Thành công: 0 | ⏳ Chờ duyệt: 0 | ❌ Thất bại: 0", font=("Arial", 9), bg="#e8f5e9", fg="#333333")
        self.lbl_session_stats.pack(side="left")
        self.lbl_session_time_range = tk.Label(card_bot, text="Thời điểm: —", font=("Arial", 8, "italic"), bg="#e8f5e9", fg="#666666")
        self.lbl_session_time_range.pack(side="right")

        # History Treeview
        tree_frame = ttk.Frame(frame)
        tree_frame.pack(fill="both", expand=True)

        tree_scroll_y = ttk.Scrollbar(tree_frame, orient="vertical")
        tree_scroll_y.pack(side="right", fill="y")
        tree_scroll_x = ttk.Scrollbar(tree_frame, orient="horizontal")
        tree_scroll_x.pack(side="bottom", fill="x")

        self.tree_history = ttk.Treeview(
            tree_frame,
            columns=("idx", "time", "group", "status", "count", "details"),
            show="headings",
            selectmode="browse",
            yscrollcommand=tree_scroll_y.set,
            xscrollcommand=tree_scroll_x.set,
        )
        tree_scroll_y.config(command=self.tree_history.yview)
        tree_scroll_x.config(command=self.tree_history.xview)

        self.tree_history.heading("idx", text="#")
        self.tree_history.heading("time", text="Thời Gian")
        self.tree_history.heading("group", text="Nhóm Facebook Mục Tiêu")
        self.tree_history.heading("status", text="Trạng Thái")
        self.tree_history.heading("count", text="Lần Đăng")
        self.tree_history.heading("details", text="Chi Tiết / Phản Hồi Từ Facebook")

        self.tree_history.column("idx", width=40, anchor="center")
        self.tree_history.column("time", width=160, anchor="center")
        self.tree_history.column("group", width=280)
        self.tree_history.column("status", width=140, anchor="center")
        self.tree_history.column("count", width=80, anchor="center")
        self.tree_history.column("details", width=360)
        self.tree_history.pack(fill="both", expand=True)

        self.tree_history.bind("<Double-1>", lambda e: self._open_history_group_url())
        self.tree_history.bind("<Return>", lambda e: self._open_history_group_url())

        # Tag styles for colors
        self.tree_history.tag_configure("SUCCESS", foreground="#2e7d32")
        self.tree_history.tag_configure("PENDING_APPROVAL", foreground="#ef6c00")
        self.tree_history.tag_configure("ACTION_BLOCKED", foreground="#c62828")
        self.tree_history.tag_configure("FAILED", foreground="#d32f2f")
        self.tree_history.tag_configure("MARKETPLACE_FORM", foreground="#6a1b9a")

        # History Context Menu on right click
        self.history_context_menu = tk.Menu(self, tearoff=0)
        self.history_context_menu.add_command(label="🚀 Đăng Lại Nhóm Này", command=self._retry_selected_history_group)
        self.history_context_menu.add_command(label="📋 Sao Chép Link Nhóm", command=self._copy_selected_history_link)
        self.history_context_menu.add_command(label="📷 Xem Ảnh Chụp Lỗi", command=self._view_error_screenshot)
        self.history_context_menu.add_separator()
        self.history_context_menu.add_command(label="🌐 Mở Link Trong Trình Duyệt", command=self._open_history_group_url)

        self.tree_history.bind("<Button-2>", self._show_history_context_menu)
        self.tree_history.bind("<Button-3>", self._show_history_context_menu)

        self._refresh_history_tab()

    def _resolve_history_sources(self):
        """Returns list of (account_label, history_path, screenshots_dir) based on account filter."""
        acct_mgr = getattr(self, "account_manager", None)
        acc_opts = ["👤 Tài khoản hiện tại"]
        self._history_account_map = {}

        if acct_mgr is not None and hasattr(acct_mgr, "list_accounts"):
            accounts = acct_mgr.list_accounts()
            if len(accounts) > 1:
                acc_opts.append("🌐 [Tất cả tài khoản]")
                for acc in accounts:
                    lbl = f"{acc.name} ({acc.id})"
                    acc_opts.append(lbl)
                    self._history_account_map[lbl] = acc

        if hasattr(self, "cbo_history_account"):
            curr = self.cbo_history_account.get()
            self.cbo_history_account["values"] = acc_opts
            if curr not in acc_opts:
                curr = "👤 Tài khoản hiện tại"
                self.cbo_history_account.set(curr)
        else:
            curr = "👤 Tài khoản hiện tại"

        if curr == "🌐 [Tất cả tài khoản]" and acct_mgr is not None:
            return [
                (a.name, str(a.history_file), a.screenshots_dir)
                for a in acct_mgr.list_accounts()
            ]
        if curr in self._history_account_map:
            a = self._history_account_map[curr]
            return [(a.name, str(a.history_file), a.screenshots_dir)]

        return [("", str(self.history_file), self.config.screenshots_dir)]

    def _refresh_history_tab(self):
        """Populates history dropdown and treeview with session summary data."""
        if not hasattr(self, "tree_history"):
            return
        sources = self._resolve_history_sources()
        sessions = []
        for acc_label, hist_path, _ in sources:
            state_mgr = StateManager(hist_path)
            for s in state_mgr.get_sessions():
                s_copy = dict(s)
                if acc_label and len(sources) > 1:
                    s_copy["_account_label"] = acc_label
                sessions.append(s_copy)
        if len(sources) > 1:
            sessions.sort(key=lambda s: s.get("start_time", ""), reverse=True)

        self._history_sessions = sessions
        self._session_combo_map = {}

        combo_values = ["🌐 [Tất cả các lần đăng]"]
        if sessions:
            for s in sessions:
                s_id = s.get("id", 1)
                dur = s.get("duration_formatted") or format_duration(s.get("duration_seconds", 0))
                tot = s.get("total_groups", len(s.get("results", [])))
                t_raw = s.get("start_time", "")
                t_fmt = t_raw[:19].replace("T", " ") if t_raw else ""
                acc_prefix = f"[{s['_account_label']}] " if s.get("_account_label") else ""
                label = f"{acc_prefix}Lần #{s_id} - {t_fmt} (⏱ {dur} - {tot} nhóm)"
                self._session_combo_map[label] = s
                combo_values.append(label)

        current_val = self.cbo_history_sessions.get()
        self.cbo_history_sessions["values"] = combo_values

        if current_val in combo_values:
            self.cbo_history_sessions.set(current_val)
        else:
            self.cbo_history_sessions.set("🌐 [Tất cả các lần đăng]")

        self._render_current_history_session()

    def _on_history_session_changed(self, event=None):
        """Triggered when user selects a different session in the combobox."""
        self._render_current_history_session()

    def _render_current_history_session(self):
        """Renders either the selected session or all sessions in the Treeview and Summary Card with filtering."""
        if not hasattr(self, "tree_history"):
            return
        self.tree_history.delete(*self.tree_history.get_children())
        selected_label = self.cbo_history_sessions.get()
        filter_val = self.cbo_history_filter.get() if hasattr(self, "cbo_history_filter") else "🌐 Tất Cả Kết Quả"

        sessions = getattr(self, "_history_sessions", [])

        if selected_label and selected_label != "🌐 [Tất cả các lần đăng]" and selected_label in getattr(self, "_session_combo_map", {}):
            # Render SINGLE session
            s = self._session_combo_map[selected_label]
            s_id = s.get("id", 1)
            s_type = "Đăng bài" if s.get("type") in ("POST", "DRY_RUN") else "Gia nhập nhóm"
            dur_str = s.get("duration_formatted") or format_duration(s.get("duration_seconds", 0))
            succ = s.get("success_count", 0)
            pend = s.get("pending_count", 0)
            fail = s.get("failed_count", 0)
            total_g = s.get("total_groups", len(s.get("results", [])))

            t_start = s.get("start_time", "")[:19].replace("T", " ")
            t_end = s.get("end_time", "")[:19].replace("T", " ")

            self.lbl_session_title.config(text=f"🏁 Lần Đăng #{s_id} ({s_type})", fg="#1b5e20")
            self.lbl_session_duration.config(text=f"⏱ Thời gian hoàn thành: {dur_str}", fg="#0d47a1")
            self.lbl_session_stats.config(
                text=f"Tổng: {total_g} nhóm | ✅ Thành công: {succ} | ⏳ Chờ duyệt: {pend} | ❌ Thất bại: {fail}"
            )
            self.lbl_session_time_range.config(text=f"Bắt đầu: {t_start} → Kết thúc: {t_end}")
            self.lbl_history_stats.config(
                text=f"Lần #{s_id} (⏱ {dur_str}) | Thành công: {succ} | Chờ duyệt: {pend} | Thất bại: {fail}"
            )

            # Insert groups of this session
            row_idx = 1
            for r in s.get("results", []):
                url = r.get("link", "")
                st = r.get("status", "UNKNOWN")
                err = r.get("details", "") or r.get("error", "—")
                raw_time = r.get("time") or s.get("start_time", "")
                t_fmt = raw_time[:19].replace("T", " ") if raw_time else "—"

                st_disp, tag = self._format_status_badge(st)
                if filter_val == "❌ Chỉ Nhóm Bị Lỗi" and tag in ("SUCCESS", "PENDING_APPROVAL"):
                    continue
                elif filter_val == "✅ Thành Công" and tag != "SUCCESS":
                    continue
                elif filter_val == "⏳ Chờ Duyệt" and tag != "PENDING_APPROVAL":
                    continue

                self.tree_history.insert(
                    "", "end",
                    values=(row_idx, t_fmt, url, st_disp, f"Lần #{s_id}", err),
                    tags=(tag,)
                )
                row_idx += 1
        else:
            # Render ALL sessions (or fallback to legacy history)
            if sessions:
                tot_dur = sum(s.get("duration_seconds", 0) for s in sessions)
                tot_dur_str = format_duration(tot_dur)
                tot_succ = sum(s.get("success_count", 0) for s in sessions)
                tot_pend = sum(s.get("pending_count", 0) for s in sessions)
                tot_fail = sum(s.get("failed_count", 0) for s in sessions)
                tot_g = sum(s.get("total_groups", 0) for s in sessions)

                self.lbl_session_title.config(text=f"🏁 Tất Cả Các Lần Đăng ({len(sessions)} lần)", fg="#1b5e20")
                self.lbl_session_duration.config(text=f"⏱ Tổng thời gian: {tot_dur_str}", fg="#0d47a1")
                self.lbl_session_stats.config(
                    text=f"Tổng: {tot_g} nhóm | ✅ Thành công: {tot_succ} | ⏳ Chờ duyệt: {tot_pend} | ❌ Thất bại: {tot_fail}"
                )
                self.lbl_session_time_range.config(text=f"Số lần đăng đã lưu: {len(sessions)}")
                self.lbl_history_stats.config(
                    text=f"Tổng: {tot_g} nhóm ({len(sessions)} lần đăng) | ✅ {tot_succ} | ⏳ {tot_pend} | ❌ {tot_fail}"
                )

                row_idx = 1
                for s in sessions:
                    s_id = s.get("id", 1)
                    for r in s.get("results", []):
                        url = r.get("link", "")
                        st = r.get("status", "UNKNOWN")
                        err = r.get("details", "") or r.get("error", "—")
                        raw_time = r.get("time") or s.get("start_time", "")
                        t_fmt = raw_time[:19].replace("T", " ") if raw_time else "—"

                        st_disp, tag = self._format_status_badge(st)
                        if filter_val == "❌ Chỉ Nhóm Bị Lỗi" and tag in ("SUCCESS", "PENDING_APPROVAL"):
                            continue
                        elif filter_val == "✅ Thành Công" and tag != "SUCCESS":
                            continue
                        elif filter_val == "⏳ Chờ Duyệt" and tag != "PENDING_APPROVAL":
                            continue

                        self.tree_history.insert(
                            "", "end",
                            values=(row_idx, t_fmt, url, st_disp, f"Lần #{s_id}", err),
                            tags=(tag,)
                        )
                        row_idx += 1
            else:
                # Legacy fallback from history dict
                data = load_from_file(str(self.history_file))
                history_dict = data.get("history", {}) if isinstance(data, dict) else {}
                items = list(history_dict.items())
                items.sort(key=lambda item: item[1].get("last_posted_at", "") if isinstance(item[1], dict) else "", reverse=True)

                succ = 0
                pend = 0
                fail = 0

                row_idx = 1
                for (url, rec) in items:
                    if not isinstance(rec, dict):
                        continue
                    status = rec.get("status", "UNKNOWN")
                    raw_time = rec.get("last_posted_at", "")
                    formatted_time = raw_time
                    if raw_time:
                        try:
                            dt = datetime.fromisoformat(raw_time)
                            local_dt = dt.astimezone()
                            formatted_time = local_dt.strftime("%Y-%m-%d %H:%M:%S")
                        except Exception:
                            formatted_time = raw_time[:19].replace("T", " ")

                    p_cnt = rec.get("post_count", 1)
                    err = rec.get("error") or "—"

                    st_disp, tag = self._format_status_badge(status)
                    if tag == "SUCCESS": succ += 1
                    elif tag == "PENDING_APPROVAL": pend += 1
                    else: fail += 1

                    if filter_val == "❌ Chỉ Nhóm Bị Lỗi" and tag in ("SUCCESS", "PENDING_APPROVAL"):
                        continue
                    elif filter_val == "✅ Thành Công" and tag != "SUCCESS":
                        continue
                    elif filter_val == "⏳ Chờ Duyệt" and tag != "PENDING_APPROVAL":
                        continue

                    self.tree_history.insert(
                        "", "end",
                        values=(row_idx, formatted_time, url, st_disp, p_cnt, err),
                        tags=(tag,)
                    )
                    row_idx += 1

                self.lbl_session_title.config(text="🏁 Lịch Sử Đăng Bài", fg="#1b5e20")
                self.lbl_session_duration.config(text="⏱ Thời gian hoàn thành: —", fg="#0d47a1")
                self.lbl_session_stats.config(text=f"Tổng: {len(items)} | ✅ {succ} | ⏳ {pend} | ❌ {fail}")
                self.lbl_history_stats.config(text=f"Tổng: {len(items)} | Thành công: {succ} | Chờ duyệt: {pend} | Thất bại: {fail}")

        # Update retry failed button state
        failed_links = self._get_current_failed_links()
        fail_cnt = len(failed_links)
        if hasattr(self, "btn_retry_failed"):
            self.btn_retry_failed.config(
                text=f"🚀 Đăng Lại Nhóm Lỗi ({fail_cnt})",
                state="normal" if fail_cnt > 0 else "disabled",
            )
        if hasattr(self, "btn_copy_failed"):
            self.btn_copy_failed.config(state="normal" if fail_cnt > 0 else "disabled")

    def _format_status_badge(self, status: str) -> Tuple[str, str]:
        """Maps status string to human label and treeview tag."""
        st = status.upper()
        if st in ("SUCCESS", "JOINED", "ALREADY_JOINED", "JOINED_SUCCESS"):
            return "✅ Thành Công", "SUCCESS"
        if st in ("PENDING_APPROVAL", "REQUESTED", "JOIN_REQUEST_SENT"):
            return "⏳ Chờ Duyệt", "PENDING_APPROVAL"
        if st == "ACTION_BLOCKED":
            return "🚫 Bị Chặn Tính Năng", "ACTION_BLOCKED"
        if st == "MARKETPLACE_FORM":
            return "🏷️ Form Bán Hàng", "MARKETPLACE_FORM"
        return "❌ Thất Bại", "FAILED"

    def _open_history_group_url(self):
        """Opens URL of selected history entry in browser."""
        sel = self.tree_history.selection()
        if not sel:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn một dòng lịch sử để mở link.")
            return
        vals = self.tree_history.item(sel[0], "values")
        for v in vals:
            if isinstance(v, str) and v.startswith("http"):
                self._open_url_in_browser(v)
                return

    def _clear_history_data(self):
        """Prompts confirmation and clears history.json and all sessions."""
        if messagebox.askyesno("Xác Nhận Xóa", "Bạn có chắc muốn xóa toàn bộ lịch sử đăng bài không?\nLưu ý: Thời gian giãn cách 24h và các lần đăng cũng sẽ được đặt lại."):
            state_mgr = StateManager(str(self.history_file))
            state_mgr.history = {}
            state_mgr.sessions = []
            state_mgr.save_history()
            self._refresh_history_tab()
            self._load_groups_and_posts()
            messagebox.showinfo("Thành Công", "Đã xóa toàn bộ lịch sử đăng bài.")

    def _show_history_context_menu(self, event):
        """Displays right-click context menu for history treeview."""
        item = self.tree_history.identify_row(event.y)
        if item:
            self.tree_history.selection_set(item)
            try:
                self.history_context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.history_context_menu.grab_release()

    def _copy_selected_history_link(self):
        """Copies URL of highlighted row in history to clipboard."""
        sel = self.tree_history.selection()
        if not sel:
            return
        vals = self.tree_history.item(sel[0], "values")
        for v in vals:
            if isinstance(v, str) and v.startswith("http"):
                self.clipboard_clear()
                self.clipboard_append(v)
                messagebox.showinfo("Đã Sao Chép", f"Đã sao chép liên kết vào Clipboard:\n{v}")
                return

    def _retry_selected_history_group(self):
        """Retries posting for the single highlighted history group."""
        sel = self.tree_history.selection()
        if not sel:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn một dòng lịch sử để đăng lại.")
            return
        vals = self.tree_history.item(sel[0], "values")
        target_url = None
        for v in vals:
            if isinstance(v, str) and v.startswith("http"):
                target_url = v
                break
        if target_url:
            if messagebox.askyesno("Đăng Lại Nhóm", f"Bạn có muốn đăng bài lại cho nhóm này không?\n\n{target_url}"):
                self._launch_worker(custom_targets=[target_url], override_cooldown=True, batch_size=1)
                self.notebook.select(self.tab_dashboard)

    def _get_current_failed_links(self) -> List[str]:
        """Extracts unique URLs of failed groups currently listed in history view."""
        failed_urls = []
        seen = set()
        if not hasattr(self, "tree_history"):
            return []
        for item in self.tree_history.get_children():
            tags = self.tree_history.item(item, "tags")
            vals = self.tree_history.item(item, "values")
            is_failed = any(t in ("FAILED", "ACTION_BLOCKED", "MARKETPLACE_FORM") for t in tags)
            if is_failed:
                for v in vals:
                    if isinstance(v, str) and v.startswith("http") and v not in seen:
                        seen.add(v)
                        failed_urls.append(v)
                        break
        return failed_urls

    def _retry_failed_groups(self):
        """Retries posting to all failed groups currently listed in history view."""
        failed_urls = self._get_current_failed_links()
        if not failed_urls:
            messagebox.showinfo("Thông Báo", "Không có nhóm nào bị lỗi để đăng lại.")
            return

        if messagebox.askyesno(
            "Đăng Lại Nhóm Lỗi",
            f"Phát hiện {len(failed_urls)} nhóm bị lỗi trong danh sách hiển thị.\n\n"
            f"Bạn có muốn đăng bài lại cho {len(failed_urls)} nhóm này ngay bây giờ không?"
        ):
            self._launch_worker(custom_targets=failed_urls, override_cooldown=True, batch_size=len(failed_urls))
            self.notebook.select(self.tab_dashboard)

    def _copy_failed_group_links(self):
        """Copies all failed group URLs currently listed to clipboard."""
        failed_urls = self._get_current_failed_links()
        if not failed_urls:
            messagebox.showinfo("Thông Báo", "Không có nhóm nào bị lỗi để sao chép.")
            return
        self.clipboard_clear()
        self.clipboard_append("\n".join(failed_urls))
        preview = "\n".join(failed_urls[:5]) + (f"\n...và {len(failed_urls) - 5} nhóm khác" if len(failed_urls) > 5 else "")
        messagebox.showinfo("Đã Sao Chép", f"Đã sao chép {len(failed_urls)} link nhóm bị lỗi vào Clipboard:\n\n{preview}")

    def _view_error_screenshot(self):
        """Opens error screenshot if available for selected history row."""
        sel = self.tree_history.selection()
        if not sel:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn một dòng lịch sử để xem ảnh lỗi.")
            return
        vals = self.tree_history.item(sel[0], "values")
        url = ""
        for v in vals:
            if isinstance(v, str) and v.startswith("http"):
                url = v
                break

        sources = self._resolve_history_sources() if hasattr(self, "_resolve_history_sources") else [("", str(self.history_file), self.config.screenshots_dir)]
        found_file = None
        if url:
            group_id = url.rstrip("/").split("/")[-1]
            matches = []
            for _, _, shot_dir in sources:
                if shot_dir.exists():
                    matches.extend(list(shot_dir.glob(f"*{group_id}*.png")))
            if matches:
                matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                found_file = matches[0]

        if found_file and found_file.exists():
            try:
                self.logger.info("📷 Mở ảnh chụp lỗi: %s", found_file)
                webbrowser.open(f"file://{found_file.resolve()}")
            except Exception as err:
                messagebox.showerror("Lỗi", f"Không thể mở ảnh: {err}")
        else:
            messagebox.showinfo("Ảnh Chụp Lỗi", f"Không tìm thấy tệp ảnh chụp lỗi cho nhóm:\n{url}")
