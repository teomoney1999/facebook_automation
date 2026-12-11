"""
Content & Target Groups tab mixin (PanedWindow container, data loading, and Groups panel).
"""

from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
import webbrowser

from browser.driver_manager import get_driver
from gui.tk_compat import ScrolledText, messagebox, tk, ttk
from helpers.common_helpers import (
    ensure_group_targets_file,
    extract_facebook_group_urls,
    load_group_targets,
    parse_group_header_info,
    save_group_targets,
)
from services.posting_plan import PostItem, load_posts_collection
from services.state_manager import StateManager


class ContentTabMixin:
    """Mixin implementing Tab 3: Target Groups management and loading links/posts."""

    def _build_tab_content(self):
        """Constructs Content & Groups tab."""
        paned = ttk.PanedWindow(self.tab_content, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=10)

        # Left: Groups List
        left_frame = ttk.Frame(paned, padding=5)
        paned.add(left_frame, weight=1)

        # Header with quick scan & join buttons
        grp_hdr_frame = ttk.Frame(left_frame)
        grp_hdr_frame.pack(fill="x", pady=(0, 6))
        ttk.Label(grp_hdr_frame, text="Danh Sách Nhóm Mục Tiêu (links.json)", style="Header.TLabel").pack(side="left")
        self.btn_join_top = ttk.Button(
            grp_hdr_frame,
            text="🤝 Tham Gia Nhóm",
            style="Action.TButton",
            command=self._start_join_groups_flow,
        )
        self.btn_join_top.pack(side="right", padx=(4, 0))
        self.btn_scan_meta_top = ttk.Button(
            grp_hdr_frame,
            text="🔍 Cập Nhật Info Nhóm",
            style="Action.TButton",
            command=self._scan_groups_metadata,
        )
        self.btn_scan_meta_top.pack(side="right")

        # Search & Filter Toolbar
        search_bar = ttk.Frame(left_frame)
        search_bar.pack(fill="x", pady=(0, 4))

        ttk.Label(search_bar, text="🔍 Tìm:", font=("Arial", 9, "bold")).pack(side="left", padx=(0, 4))
        self.entry_group_search = ttk.Entry(search_bar, width=18)
        self.entry_group_search.pack(side="left", padx=(0, 6))
        self.entry_group_search.bind("<KeyRelease>", lambda e: self._filter_groups_table())

        self.cbo_group_filter = ttk.Combobox(
            search_bar,
            state="readonly",
            width=14,
            values=["🌐 Tất Cả", "✅ Đã Vào", "⏳ Chờ Duyệt", "❌ Chưa Vào", "🚫 Bị Chặn", "⏳ Đang Cooldown"],
        )
        self.cbo_group_filter.set("🌐 Tất Cả")
        self.cbo_group_filter.pack(side="left", padx=(0, 6))
        self.cbo_group_filter.bind("<<ComboboxSelected>>", lambda e: self._filter_groups_table())

        ttk.Button(search_bar, text="🧹 Xóa Lọc", command=self._clear_group_search).pack(side="left", padx=(0, 6))

        self.lbl_group_search_count = ttk.Label(search_bar, text="0 nhóm", font=("Arial", 8, "italic"), foreground="gray")
        self.lbl_group_search_count.pack(side="right")

        # Groups Treeview
        tree_scroll = ttk.Scrollbar(left_frame)
        tree_scroll.pack(side="right", fill="y")

        self.tree_groups = ttk.Treeview(
            left_frame,
            columns=("idx", "name", "members", "privacy", "membership", "url", "cooldown"),
            show="headings",
            selectmode="extended",
            yscrollcommand=tree_scroll.set,
            height=15,
        )
        tree_scroll.config(command=self.tree_groups.yview)

        self.tree_groups.heading("idx", text="#")
        self.tree_groups.heading("name", text="Tên Nhóm")
        self.tree_groups.heading("members", text="Thành Viên")
        self.tree_groups.heading("privacy", text="Loại Nhóm")
        self.tree_groups.heading("membership", text="Tham Gia")
        self.tree_groups.heading("url", text="Đường Dẫn URL Nhóm")
        self.tree_groups.heading("cooldown", text="Cooldown 24h")

        self.tree_groups.column("idx", width=35, anchor="center")
        self.tree_groups.column("name", width=140)
        self.tree_groups.column("members", width=70, anchor="center")
        self.tree_groups.column("privacy", width=75, anchor="center")
        self.tree_groups.column("membership", width=95, anchor="center")
        self.tree_groups.column("url", width=200)
        self.tree_groups.column("cooldown", width=100, anchor="center")
        self.tree_groups.pack(fill="both", expand=True, pady=5)

        # Keyboard & mouse shortcuts
        self.tree_groups.bind("<Delete>", lambda e: self._remove_selected_group())
        self.tree_groups.bind("<BackSpace>", lambda e: self._remove_selected_group())
        self.tree_groups.bind("<Control-v>", lambda e: self._paste_groups_from_clipboard())
        self.tree_groups.bind("<Command-v>", lambda e: self._paste_groups_from_clipboard())
        self.tree_groups.bind("<Double-1>", self._on_group_row_double_click)
        self.tree_groups.bind("<Button-1>", self._on_group_tree_press)
        self.tree_groups.bind("<B1-Motion>", self._on_group_tree_drag)
        self.tree_groups.bind("<ButtonRelease-1>", self._on_group_tree_click)
        self.tree_groups.bind("<Return>", self._on_group_row_double_click)
        left_frame.bind("<Button-1>", self._deselect_groups)
        grp_hdr_frame.bind("<Button-1>", self._deselect_groups)

        # Context Menu on right click
        self.group_context_menu = tk.Menu(self, tearoff=0)
        self.group_context_menu.add_command(label="🚀 Đăng Bài Cho Nhóm Này", command=self._start_post_to_selected_groups)
        self.group_context_menu.add_command(label="🤝 Tham Gia Nhóm Này", command=self._start_join_groups_flow)
        self.group_context_menu.add_command(label="🌐 Mở Trong Trình Duyệt", command=self._open_selected_group_url)
        self.group_context_menu.add_command(label="🔍 Quét Thông Tin Nhóm", command=self._scan_groups_metadata)
        self.group_context_menu.add_separator()
        self.group_context_menu.add_command(label="❌ Xóa Khỏi Danh Sách", command=self._remove_selected_group)

        def _show_context_menu(event):
            item = self.tree_groups.identify_row(event.y)
            if item:
                if item not in self.tree_groups.selection():
                    self.tree_groups.selection_set(item)
                self.group_context_menu.post(event.x_root, event.y_root)

        self.tree_groups.bind("<Button-2>", _show_context_menu)
        self.tree_groups.bind("<Button-3>", _show_context_menu)

        # Buttons under groups (Organized in 2 clear rows to prevent clipping)
        grp_btn_row1 = ttk.Frame(left_frame)
        grp_btn_row1.pack(fill="x", pady=(4, 2))

        ttk.Button(grp_btn_row1, text="➕ Thêm Nhóm...", command=self._add_group_prompt).pack(side="left", padx=2, fill="x", expand=True)
        ttk.Button(grp_btn_row1, text="📋 Dán Clipboard", command=self._paste_groups_from_clipboard).pack(side="left", padx=2, fill="x", expand=True)
        ttk.Button(grp_btn_row1, text="❌ Xóa Chọn", command=self._remove_selected_group).pack(side="left", padx=2, fill="x", expand=True)
        ttk.Button(grp_btn_row1, text="🔄 Tải Lại", command=self._reload_groups_file).pack(side="left", padx=2, fill="x", expand=True)
        ttk.Button(grp_btn_row1, text="💾 Lưu File", style="Action.TButton", command=self._save_groups_file).pack(side="left", padx=2, fill="x", expand=True)

        # Quick Join Timing & Batch Config Row (Cooldown & Delays)
        grp_join_cfg_row = ttk.Frame(left_frame)
        grp_join_cfg_row.pack(fill="x", pady=(2, 2))

        ttk.Label(grp_join_cfg_row, text="⏱ Giãn cách join:", font=("Arial", 9, "bold")).pack(side="left", padx=(2, 2))
        self.entry_join_min = ttk.Spinbox(grp_join_cfg_row, from_=1.0, to=300.0, width=5)
        self.entry_join_min.set(str(getattr(self.config, "join_delay_min", 15.0)))
        self.entry_join_min.pack(side="left", padx=1)
        ttk.Label(grp_join_cfg_row, text="s -", font=("Arial", 9)).pack(side="left", padx=1)
        self.entry_join_max = ttk.Spinbox(grp_join_cfg_row, from_=1.0, to=600.0, width=5)
        self.entry_join_max.set(str(getattr(self.config, "join_delay_max", 35.0)))
        self.entry_join_max.pack(side="left", padx=1)
        ttk.Label(grp_join_cfg_row, text="s | Tối đa:", font=("Arial", 9)).pack(side="left", padx=(4, 2))
        self.entry_join_limit = ttk.Spinbox(grp_join_cfg_row, from_=1, to=100, width=4)
        self.entry_join_limit.set(str(getattr(self.config, "join_limit", 10)))
        self.entry_join_limit.pack(side="left", padx=1)
        ttk.Label(grp_join_cfg_row, text="nhóm/ca", font=("Arial", 9)).pack(side="left", padx=2)

        grp_btn_row2 = ttk.Frame(left_frame)
        grp_btn_row2.pack(fill="x", pady=(2, 4))

        self.btn_post_selected = ttk.Button(
            grp_btn_row2,
            text="🚀 Đăng Bài Đã Chọn",
            style="Action.TButton",
            command=self._start_post_to_selected_groups,
        )
        self.btn_post_selected.pack(side="left", padx=2, fill="x", expand=True)

        self.btn_scan_meta = ttk.Button(
            grp_btn_row2,
            text="🔍 Tìm & Cập Nhật Info",
            style="Action.TButton",
            command=self._scan_groups_metadata,
        )
        self.btn_scan_meta.pack(side="left", padx=2, fill="x", expand=True)

        self.btn_join_groups = ttk.Button(
            grp_btn_row2,
            text="🤝 Tham Gia Nhóm",
            style="Action.TButton",
            command=self._start_join_groups_flow,
        )
        self.btn_join_groups.pack(side="left", padx=2, fill="x", expand=True)

        ttk.Button(grp_btn_row2, text="🌐 Mở Link Trình Duyệt", command=self._open_selected_group_url).pack(side="left", padx=2)

        # Right: Content & Drafts Editor
        self._build_drafts_pane(paned)

        # Load initial data
        self._load_groups_and_posts()

    def _load_groups_and_posts(self):
        """Loads links.json and posts.json into the UI."""
        # 1. Load groups (Ensure file exists with valid contract schema if missing)
        ensure_group_targets_file(str(self.links_file))
        state_mgr = StateManager(str(self.history_file))
        self._all_groups_cache = []

        if self.links_file.exists():
            try:
                targets = load_group_targets(str(self.links_file))
                for g in targets:
                    url = g["url"]
                    in_cd, rem_secs = state_mgr.is_in_cooldown(url, cooldown_hours=self.config.cooldown_hours)
                    if in_cd:
                        rem_h = round(rem_secs / 3600.0, 1)
                        status_str = f"⏳ Chờ {rem_h}h"
                    else:
                        status_str = "🟢 Sẵn sàng"

                    g_name = g.get("name", "—")
                    g_members = g.get("members", "—")
                    g_privacy = g.get("privacy", "—")

                    # Membership Status Badge
                    raw_mb = g.get("membership")
                    if raw_mb in ("ALREADY_JOINED", "JOINED_SUCCESS"):
                        membership_str = "✅ Đã vào"
                    elif raw_mb in ("PENDING_APPROVAL", "JOIN_REQUEST_SENT"):
                        membership_str = "⏳ Chờ duyệt"
                    elif raw_mb in ("NOT_JOINED", "NEEDS_JOIN"):
                        membership_str = "❌ Chưa vào"
                    elif raw_mb == "ACTION_BLOCKED":
                        membership_str = "🚫 Bị chặn"
                    else:
                        membership_str = "—"

                    self._all_groups_cache.append({
                        "url": url,
                        "name": g_name,
                        "members": g_members,
                        "privacy": g_privacy,
                        "membership": membership_str,
                        "raw_membership": raw_mb,
                        "cooldown": status_str,
                        "in_cd": in_cd,
                        "updated_at": g.get("updated_at"),
                    })
            except Exception as err:
                self.logger.error("Lỗi đọc links.json: %s", err)

        self._filter_groups_table()

        # 2. Load post drafts collection
        try:
            self.posts = load_posts_collection(str(self.posts_file))
        except Exception as err:
            self.logger.error("Lỗi đọc posts.json: %s", err)
            self.posts = []

        if not self.posts:
            self.posts = [
                PostItem(
                    id="post_1",
                    name="Bản nháp 01",
                    content="",
                    images=[],
                    is_selected=True,
                    status="draft",
                )
            ]

        # Enforce single-post selection on load (normalize legacy multi-select posts.json)
        selected_indices = [idx for idx, p in enumerate(self.posts) if p.is_selected]
        if len(selected_indices) > 1:
            keep_idx = selected_indices[0]
            for idx, p in enumerate(self.posts):
                p.is_selected = (idx == keep_idx)

        self.active_draft_idx = min(max(0, self.active_draft_idx), len(self.posts) - 1)
        self._refresh_drafts_ui()

    def _filter_groups_table(self):
        """Filters self.tree_groups according to search keyword and status filter."""
        if not hasattr(self, "tree_groups"):
            return
        keyword = self.entry_group_search.get().strip().lower() if hasattr(self, "entry_group_search") else ""
        status_flt = self.cbo_group_filter.get() if hasattr(self, "cbo_group_filter") else "🌐 Tất Cả"

        self.tree_groups.delete(*self.tree_groups.get_children())
        filtered = []
        for g in getattr(self, "_all_groups_cache", []):
            if keyword:
                name_match = keyword in str(g.get("name", "")).lower()
                url_match = keyword in str(g.get("url", "")).lower()
                if not (name_match or url_match):
                    continue

            mb = str(g.get("membership", ""))
            cd = str(g.get("cooldown", ""))
            if status_flt == "✅ Đã Vào" and "Đã vào" not in mb:
                continue
            elif status_flt == "⏳ Chờ Duyệt" and "Chờ duyệt" not in mb:
                continue
            elif status_flt == "❌ Chưa Vào" and "Chưa vào" not in mb:
                continue
            elif status_flt == "🚫 Bị Chặn" and "Bị chặn" not in mb:
                continue
            elif status_flt == "⏳ Đang Cooldown" and "Chờ" not in cd:
                continue

            filtered.append(g)

        for idx, g in enumerate(filtered, 1):
            self.tree_groups.insert(
                "", "end",
                values=(
                    idx,
                    g.get("name", "—"),
                    g.get("members", "—"),
                    g.get("privacy", "—"),
                    g.get("membership", "—"),
                    g.get("url", ""),
                    g.get("cooldown", "🟢 Sẵn sàng"),
                ),
            )

        total_cnt = len(getattr(self, "_all_groups_cache", []))
        if hasattr(self, "lbl_group_search_count"):
            if keyword or status_flt != "🌐 Tất Cả":
                self.lbl_group_search_count.config(text=f"{len(filtered)} / {total_cnt} nhóm")
            else:
                self.lbl_group_search_count.config(text=f"{total_cnt} nhóm")

    def _clear_group_search(self):
        """Resets group search entry and status filter."""
        if hasattr(self, "entry_group_search"):
            self.entry_group_search.delete(0, "end")
        if hasattr(self, "cbo_group_filter"):
            self.cbo_group_filter.set("🌐 Tất Cả")
        self._filter_groups_table()

    def _get_group_url_from_item(self, item) -> str:
        """Safely extracts group URL from a tree_groups row."""
        try:
            vals = self.tree_groups.item(item, "values")
            for v in vals:
                if str(v).startswith("http"):
                    return str(v)
        except Exception:
            pass
        return ""

    def _start_join_groups_flow(self):
        """
        Coordinates the flow to verify and join Facebook groups.
        If a group is already joined, it skips; if not, it executes the join group flow.
        """
        selected_items = self.tree_groups.selection()
        target_items = selected_items if selected_items else self.tree_groups.get_children()

        if not target_items:
            messagebox.showinfo("Thông Báo", "Danh sách nhóm mục tiêu đang rỗng.")
            return

        target_urls = [self._get_group_url_from_item(it) for it in target_items if self._get_group_url_from_item(it)]
        if not target_urls:
            messagebox.showwarning("Cảnh Báo", "Không tìm thấy URL hợp lệ trong các nhóm đã chọn.")
            return

        # Pre-check local status to inform user
        already_joined_cnt = 0
        for it in target_items:
            vals = self.tree_groups.item(it, "values")
            for v in vals:
                if "Đã vào" in str(v):
                    already_joined_cnt += 1
                    break

        if already_joined_cnt == len(target_urls) and len(target_urls) > 0:
            if not messagebox.askyesno(
                "Đã Tham Gia",
                f"Tất cả {len(target_urls)} nhóm được chọn đều đã có trạng thái 'Đã vào'.\n\n"
                "Bạn có muốn kiểm tra lại trạng thái thực tế trên Facebook không?"
            ):
                return

        join_min = None
        join_max = None
        join_limit = None
        if hasattr(self, "entry_join_min") and hasattr(self, "entry_join_max"):
            try:
                join_min = float(self.entry_join_min.get().strip())
                join_max = float(self.entry_join_max.get().strip())
            except ValueError:
                pass
        if hasattr(self, "entry_join_limit"):
            try:
                join_limit = int(self.entry_join_limit.get().strip())
            except ValueError:
                pass

        eff_min = join_min if join_min is not None else getattr(self.config, "join_delay_min", 15.0)
        eff_max = join_max if join_max is not None else getattr(self.config, "join_delay_max", 35.0)
        eff_limit = join_limit if join_limit is not None else getattr(self.config, "join_limit", 10)

        self.logger.info(
            "🤝 Bắt đầu quy trình kiểm tra & tham gia cho %d nhóm mục tiêu (Giãn cách: %.1f-%.1fs, Tối đa: %d nhóm)...",
            len(target_urls),
            eff_min,
            eff_max,
            eff_limit,
        )
        self._launch_worker(
            dry_run=False,
            check_dom=False,
            join_mode=True,
            custom_targets=target_urls,
            batch_size=eff_limit,
            join_delay_min=eff_min,
            join_delay_max=eff_max,
        )

    def _start_post_to_selected_groups(self):
        """
        Initiates posting workflow specifically for the group(s) selected in the treeview.
        Checks cooldown and asks user confirmation before overriding cooldown if needed.
        """
        selected_items = self.tree_groups.selection()
        if not selected_items:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn ít nhất một nhóm trong danh sách để đăng bài.")
            return

        target_urls = [self._get_group_url_from_item(it) for it in selected_items if self._get_group_url_from_item(it)]
        if not target_urls:
            messagebox.showwarning("Cảnh Báo", "Không tìm thấy URL hợp lệ trong các nhóm đã chọn.")
            return

        # Pre-check cooldown
        state_mgr = StateManager(str(self.history_file))
        cd_groups = []
        for u in target_urls:
            in_cd, last_time = state_mgr.is_in_cooldown(u, cooldown_hours=self.config.cooldown_hours)
            if in_cd:
                cd_groups.append((u, last_time))

        override_cooldown = False
        if cd_groups:
            msg = f"Có {len(cd_groups)}/{len(target_urls)} nhóm đang trong thời gian giãn cách Cooldown ({self.config.cooldown_hours}h):\n"
            for u, t in cd_groups[:3]:
                if isinstance(t, (int, float)):
                    rem_m = int(t // 60)
                    rem_h = rem_m // 60
                    t_str = f"còn lại {rem_h}h {rem_m % 60}p" if rem_h > 0 else f"còn lại {rem_m} phút"
                elif hasattr(t, "strftime"):
                    t_str = t.strftime("%H:%M %d/%m")
                else:
                    t_str = str(t) if t else "gần đây"
                msg += f"• {u} ({t_str})\n"
            if len(cd_groups) > 3:
                msg += f"... và {len(cd_groups) - 3} nhóm khác.\n"
            msg += "\nBạn có muốn bỏ qua Cooldown và tiếp tục đăng bài vào nhóm này không?"
            if not messagebox.askyesno("Cảnh Báo Cooldown", msg):
                return
            override_cooldown = True

        self.logger.info("🚀 Bắt đầu đăng bài cho %d nhóm đã chọn: %s", len(target_urls), ", ".join(target_urls))
        self._launch_worker(
            dry_run=False,
            check_dom=False,
            batch_size=len(target_urls),
            custom_targets=target_urls,
            override_cooldown=override_cooldown,
        )

    def _add_group_prompt(self):
        """Dialog to paste/add multiple Facebook group URLs at once."""
        dialog = tk.Toplevel(self)
        dialog.title("Thêm Nhóm Mục Tiêu (Hỗ trợ dán hàng loạt)")
        dialog.geometry("540x360")
        dialog.transient(self)

        ttk.Label(
            dialog,
            text="Dán danh sách link nhóm Facebook vào đây (mỗi link 1 dòng hoặc cách nhau bởi dấu cách, phẩy):",
            font=("Arial", 10),
        ).pack(pady=(12, 4), padx=12, anchor="w")

        txt = ScrolledText(dialog, wrap="word", height=10, font=("Arial", 10))
        txt.pack(fill="both", expand=True, padx=12, pady=5)
        txt.focus()

        btn_row = ttk.Frame(dialog)
        btn_row.pack(fill="x", padx=12, pady=10)

        def paste_cb():
            try:
                txt.insert(tk.END, self.clipboard_get() + "\n")
            except Exception:
                pass

        ttk.Button(btn_row, text="📋 Dán từ Clipboard", command=paste_cb).pack(side="left")

        def do_add():
            raw = txt.get("1.0", tk.END)
            extracted = extract_facebook_group_urls(raw)
            if not extracted:
                messagebox.showwarning("Không Có Link", "Không tìm thấy URL nhóm Facebook hợp lệ nào. Vui lòng kiểm tra lại.")
                return

            if not hasattr(self, "_all_groups_cache") or self._all_groups_cache is None:
                self._all_groups_cache = []
            existing = {g.get("url") for g in self._all_groups_cache if g.get("url")}
            state_mgr = StateManager(str(self.history_file))
            added = 0

            for url in extracted:
                if url not in existing:
                    existing.add(url)
                    in_cd, rem_secs = state_mgr.is_in_cooldown(url, cooldown_hours=self.config.cooldown_hours)
                    status_str = f"⏳ Chờ {round(rem_secs/3600.0, 1)}h" if in_cd else "🟢 Sẵn sàng"
                    self._all_groups_cache.append({
                        "url": url,
                        "name": "—",
                        "members": "—",
                        "privacy": "—",
                        "membership": "—",
                        "raw_membership": None,
                        "cooldown": status_str,
                        "in_cd": in_cd,
                        "updated_at": None,
                    })
                    added += 1

            self._filter_groups_table()
            self._save_groups_file(silent=True)
            self.logger.info("Đã thêm %d nhóm mới vào danh sách (tự động đồng bộ links.json).", added)
            dialog.destroy()
            messagebox.showinfo("Thành Công", f"Đã trích xuất và thêm {added} nhóm mới thành công!")

        ttk.Button(btn_row, text="➕ Thêm Vào Danh Sách", style="Action.TButton", command=do_add).pack(side="right")
        ttk.Button(btn_row, text="Hủy", command=dialog.destroy).pack(side="right", padx=5)

        txt.bind("<Control-Return>", lambda e: do_add())
        txt.bind("<Command-Return>", lambda e: do_add())

    def _remove_selected_group(self):
        """Removes highlighted group(s) from Treeview and auto-syncs links.json."""
        selected = self.tree_groups.selection()
        if not selected:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn ít nhất một nhóm để xóa.")
            return

        urls_to_remove = set()
        for item in selected:
            u = self._get_group_url_from_item(item)
            if u:
                urls_to_remove.add(u)
            self.tree_groups.delete(item)

        if hasattr(self, "_all_groups_cache") and self._all_groups_cache:
            self._all_groups_cache = [g for g in self._all_groups_cache if g.get("url") not in urls_to_remove]

        self._filter_groups_table()
        self._save_groups_file(silent=True)
        self.logger.info("Đã xóa %d nhóm khỏi danh sách (tự động đồng bộ links.json).", len(urls_to_remove))

    def _paste_groups_from_clipboard(self):
        """Pastes and sanitizes URLs from clipboard, auto-syncing to links.json."""
        try:
            cb_text = self.clipboard_get()
            extracted = extract_facebook_group_urls(cb_text)
            if not extracted:
                messagebox.showinfo("Clipboard", "Không tìm thấy URL nhóm Facebook hợp lệ trong Clipboard.")
                return

            if not hasattr(self, "_all_groups_cache") or self._all_groups_cache is None:
                self._all_groups_cache = []
            existing = {g.get("url") for g in self._all_groups_cache if g.get("url")}

            state_mgr = StateManager(str(self.history_file))
            added_count = 0

            for url in extracted:
                if url not in existing:
                    existing.add(url)
                    in_cd, rem_secs = state_mgr.is_in_cooldown(url, cooldown_hours=self.config.cooldown_hours)
                    status_str = f"⏳ Chờ {round(rem_secs/3600.0, 1)}h" if in_cd else "🟢 Sẵn sàng"
                    self._all_groups_cache.append({
                        "url": url,
                        "name": "—",
                        "members": "—",
                        "privacy": "—",
                        "membership": "—",
                        "raw_membership": None,
                        "cooldown": status_str,
                        "in_cd": in_cd,
                        "updated_at": None,
                    })
                    added_count += 1

            self._filter_groups_table()
            self._save_groups_file(silent=True)
            self.logger.info("Đã dán và tự động lưu %d nhóm mới từ Clipboard.", added_count)
            messagebox.showinfo("Thành Công", f"Đã trích xuất và thêm {added_count} nhóm mới từ Clipboard (Đã tự động lưu).")
        except Exception as err:
            messagebox.showerror("Lỗi Clipboard", f"Không thể đọc Clipboard: {err}")

    def _open_url_in_browser(self, url: str):
        """Opens given URL in system default browser (Chrome)."""
        if not url or not url.startswith("http"):
            return
        try:
            self.logger.info("🌐 Mở liên kết Facebook trong trình duyệt: %s", url)
            webbrowser.open(url)
        except Exception as err:
            self.logger.warning("Không thể mở trình duyệt cho link %s: %s", url, err)

    def _open_selected_group_url(self):
        """Opens selected group URL from tree_groups in browser."""
        selected = self.tree_groups.selection()
        if not selected:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn ít nhất một nhóm để mở link.")
            return
        for item in selected:
            url = self._get_group_url_from_item(item)
            if url:
                self._open_url_in_browser(url)

    def _on_group_row_double_click(self, event=None):
        """Handler for double click or Enter key on group row."""
        item = self.tree_groups.focus()
        if item:
            url = self._get_group_url_from_item(item)
            if url:
                self._open_url_in_browser(url)

    def _deselect_groups(self, event=None):
        """Clears selection in target groups Treeview when clicking outside."""
        if hasattr(self, "tree_groups"):
            self.tree_groups.selection_set([])
            self._drag_start_item = None
            self._is_dragging_groups = False

    def _on_group_tree_press(self, event):
        """Handles mouse press: deselects when clicking empty space, prepares drag-select."""
        region = self.tree_groups.identify_region(event.x, event.y)
        if region in ("heading", "separator"):
            return
        item = self.tree_groups.identify_row(event.y)
        if not item:
            self._deselect_groups()
            return "break"
        self._drag_start_item = item
        self._is_dragging_groups = False
        self._drag_start_ctrl = bool(event.state & (0x0004 | 0x0008))
        self._drag_initial_sel = set(self.tree_groups.selection())

    def _on_group_tree_drag(self, event):
        """Selects multiple groups by dragging mouse over rows."""
        children = self.tree_groups.get_children("")
        if not children:
            return
        curr = self.tree_groups.identify_row(event.y)
        if not getattr(self, "_drag_start_item", None):
            if curr and curr in children:
                self._drag_start_item = curr
            else:
                return
        if self._drag_start_item not in children:
            return

        h = self.tree_groups.winfo_height()
        if not curr:
            if event.y > h:
                curr = children[-1]
                self.tree_groups.yview_scroll(1, "units")
            elif event.y < 0:
                curr = children[0]
                self.tree_groups.yview_scroll(-1, "units")
            else:
                curr = children[-1]
        if curr not in children:
            return

        if curr != self._drag_start_item:
            self._is_dragging_groups = True

        idx_start = children.index(self._drag_start_item)
        idx_curr = children.index(curr)
        low, high = min(idx_start, idx_curr), max(idx_start, idx_curr)
        dragged_items = children[low : high + 1]

        if getattr(self, "_drag_start_ctrl", False):
            self.tree_groups.selection_set(list(self._drag_initial_sel.union(dragged_items)))
        else:
            self.tree_groups.selection_set(dragged_items)

    def _on_group_tree_click(self, event):
        """Handler for click on group Treeview; if URL column clicked and not dragging, opens in browser."""
        was_dragging = getattr(self, "_is_dragging_groups", False)
        self._is_dragging_groups = False
        self._drag_start_item = None
        if was_dragging:
            return "break"
        region = self.tree_groups.identify_region(event.x, event.y)
        if region == "cell":
            col = self.tree_groups.identify_column(event.x)
            if col in ("#5", "#6"):
                item = self.tree_groups.identify_row(event.y)
                if item:
                    url = self._get_group_url_from_item(item)
                    if url:
                        self._open_url_in_browser(url)

    def _reload_groups_file(self):
        """Reloads groups from links.json into the UI."""
        self._load_groups_and_posts()
        count = len(self.tree_groups.get_children())
        self.logger.info("🔄 Đã nạp lại %d nhóm từ file links.json vào GUI.", count)
        messagebox.showinfo("Nạp Lại", f"Đã nạp lại {count} nhóm từ file links.json thành công!")

    def _save_groups_file(self, silent: bool = False):
        """Persists groups into links.json with structured metadata and timestamps, preserving hidden filtered rows."""
        now_iso = datetime.now(timezone.utc).isoformat()
        existing_targets = {t["url"].rstrip("/"): t for t in load_group_targets(str(self.links_file))}

        groups = []
        if getattr(self, "_all_groups_cache", None) is not None:
            for g in self._all_groups_cache:
                url = g.get("url")
                if not url:
                    continue
                clean_u = url.rstrip("/")
                prev_updated = existing_targets.get(clean_u, {}).get("updated_at")
                prev_membership = existing_targets.get(clean_u, {}).get("membership")
                name_val = g.get("name", "—")
                up_at = g.get("updated_at") or (now_iso if name_val and name_val != "—" else prev_updated)

                raw_mb = g.get("raw_membership") or prev_membership
                row_mb = str(g.get("membership", ""))
                if "Đã vào" in row_mb:
                    membership_val = "ALREADY_JOINED"
                elif "Chờ duyệt" in row_mb:
                    membership_val = "PENDING_APPROVAL"
                elif "Chưa vào" in row_mb:
                    membership_val = "NOT_JOINED"
                elif "Bị chặn" in row_mb:
                    membership_val = "ACTION_BLOCKED"
                else:
                    membership_val = raw_mb

                groups.append({
                    "url": url,
                    "name": name_val,
                    "members": g.get("members", "—"),
                    "privacy": g.get("privacy", "—"),
                    "membership": membership_val,
                    "updated_at": up_at,
                })
        else:
            for item in self.tree_groups.get_children():
                vals = self.tree_groups.item(item, "values")
                url = self._get_group_url_from_item(item)
                if not url:
                    continue
                clean_u = url.rstrip("/")
                prev_updated = existing_targets.get(clean_u, {}).get("updated_at")
                prev_membership = existing_targets.get(clean_u, {}).get("membership")
                name_val = vals[1] if len(vals) > 1 else "—"

                if name_val and name_val != "—":
                    up_at = prev_updated or now_iso
                else:
                    up_at = None

                membership_val = prev_membership
                row_mb = str(vals[4]) if len(vals) > 4 else ""
                if "Đã vào" in row_mb:
                    membership_val = "ALREADY_JOINED"
                elif "Chờ duyệt" in row_mb:
                    membership_val = "PENDING_APPROVAL"
                elif "Chưa vào" in row_mb:
                    membership_val = "NOT_JOINED"
                elif "Bị chặn" in row_mb:
                    membership_val = "ACTION_BLOCKED"

                groups.append({
                    "url": url,
                    "name": name_val,
                    "members": vals[2] if len(vals) > 2 else "—",
                    "privacy": vals[3] if len(vals) > 3 else "—",
                    "membership": membership_val,
                    "updated_at": up_at,
                })

        try:
            save_group_targets(str(self.links_file), groups)
            if hasattr(self, "_refresh_accounts_panel"):
                self._refresh_accounts_panel()
            if not silent:
                messagebox.showinfo("Đã Lưu", f"Đã lưu {len(groups)} nhóm vào links.json!")
            self.logger.info("Đã lưu danh sách %d nhóm từ Desktop GUI vào links.json.", len(groups))
        except Exception as err:
            if not silent:
                messagebox.showerror("Lỗi Ghi File", f"Không thể lưu links.json: {err}")

    def _set_scan_buttons_state(self, state: str):
        """Enables or disables metadata scan, post selected, and group join buttons."""
        for btn_name in ["btn_scan_meta", "btn_scan_meta_top", "btn_join_groups", "btn_join_top", "btn_post_selected"]:
            btn = getattr(self, btn_name, None)
            if btn:
                try:
                    btn.configure(state=state)
                except Exception:
                    pass

    def _scan_groups_metadata(self):
        """Scans Facebook groups in Chrome to fetch Name, Member count, and Privacy, saving to links.json."""
        selected = self.tree_groups.selection()
        target_items = selected if selected else self.tree_groups.get_children()

        if not target_items:
            messagebox.showinfo("Thông Báo", "Danh sách nhóm đang rỗng.")
            return

        urls_to_scan = [self._get_group_url_from_item(it) for it in target_items if self._get_group_url_from_item(it)]
        raw_acc_id = getattr(self, "active_account_id", "default")
        acc_id = raw_acc_id if isinstance(raw_acc_id, str) and raw_acc_id else "default"
        scan_config = self.config
        scan_links_file = str(self.links_file)
        scan_logger = self.logger
        if hasattr(self, "account_manager"):
            try:
                from helpers.logger import get_account_logger
                scan_logger = get_account_logger(acc_id, scan_config.logs_dir / "bot.log")
            except Exception:
                pass

        self._set_scan_buttons_state("disabled")
        scan_logger.info("🔍 Bắt đầu quét thông tin cho %d nhóm Facebook...", len(urls_to_scan))

        def _run_scan(job=None):
            scanned_updates = {}
            try:
                from selenium.webdriver.common.by import By
                from services.group_verifier import GroupMembershipVerifier
                local_sel = scan_config.json_dir / "selectors.json"
                shared_sel = getattr(scan_config, "selectors_file", local_sel)
                selectors_path = str(local_sel if local_sel.is_file() else shared_sel)
                verifier = GroupMembershipVerifier(selectors_path=selectors_path)
                with get_driver(scan_config) as driver:
                    for idx, url in enumerate(urls_to_scan, 1):
                        if self.stop_event.is_set() or (job and job.stop_event.is_set()):
                            scan_logger.warning("🛑 Dừng quét thông tin nhóm theo yêu cầu.")
                            break
                        scan_logger.info("🔍 [%d/%d] Đang tải thông tin nhóm: %s", idx, len(urls_to_scan), url)
                        try:
                            driver.get(url)
                            time.sleep(2.5)
                            raw_title = driver.title or ""
                            try:
                                h1_el = driver.find_element(By.XPATH, "//div[@role='main']//h1 | //h1")
                                if h1_el and h1_el.text.strip():
                                    raw_title = h1_el.text.strip()
                            except Exception:
                                pass

                            sub_parts = []
                            try:
                                spans = driver.find_elements(By.XPATH, "//div[@role='main']//span")
                                for sp in spans[:40]:
                                    txt = sp.text.strip()
                                    if txt and any(k in txt.lower() for k in ["thành viên", "member", "người tham gia", "công khai", "public", "riêng tư", "private"]):
                                        if txt not in sub_parts:
                                            sub_parts.append(txt)
                            except Exception:
                                pass
                            sub_text = " · ".join(sub_parts)

                            mem_status = verifier.check_status(driver)
                            if mem_status.value == "UNKNOWN":
                                time.sleep(1.5)
                                mem_status = verifier.check_status(driver)
                            raw_mb = mem_status.value
                            if raw_mb in ("ALREADY_JOINED", "JOINED_SUCCESS"):
                                membership_str = "✅ Đã vào"
                            elif raw_mb in ("PENDING_APPROVAL", "JOIN_REQUEST_SENT"):
                                membership_str = "⏳ Chờ duyệt"
                            elif raw_mb in ("NOT_JOINED", "NEEDS_JOIN"):
                                membership_str = "❌ Chưa vào"
                            elif raw_mb == "ACTION_BLOCKED":
                                membership_str = "🚫 Bị chặn"
                            else:
                                membership_str = "—"

                            info = parse_group_header_info(raw_title, sub_text, membership=raw_mb)
                            scanned_updates[url.rstrip("/")] = (info, raw_mb, membership_str)
                            if job:
                                job.update_progress(idx, len(urls_to_scan), details=f"Quét {idx}/{len(urls_to_scan)}")

                            def update_row(u=url, inf=info, mb_badge=membership_str, target_acc=acc_id):
                                if getattr(self, "active_account_id", "default") != target_acc:
                                    return
                                for item in self.tree_groups.get_children():
                                    if self._get_group_url_from_item(item) == u:
                                        vals = list(self.tree_groups.item(item, "values"))
                                        vals[1] = inf.get("name", "—")
                                        vals[2] = inf.get("members", "—")
                                        vals[3] = inf.get("privacy", "—")
                                        vals[4] = mb_badge
                                        self.tree_groups.item(item, values=vals)
                                        break
                            if hasattr(self, "_ui_call"):
                                self._ui_call(update_row)
                            else:
                                self.after(0, update_row)

                        except Exception as e:
                            scan_logger.warning("Không thể đọc thông tin nhóm %s: %s", url, e)

                def _finish():
                    if getattr(self, "active_account_id", "default") == acc_id:
                        self._save_groups_file(silent=True)
                    elif scanned_updates:
                        existing = load_group_targets(scan_links_file)
                        now_iso = datetime.now(timezone.utc).isoformat()
                        for g in existing:
                            key = g.get("url", "").rstrip("/")
                            if key in scanned_updates:
                                inf, raw_mb, _ = scanned_updates[key]
                                g["name"] = inf.get("name", g.get("name", "—"))
                                g["members"] = inf.get("members", g.get("members", "—"))
                                g["privacy"] = inf.get("privacy", g.get("privacy", "—"))
                                g["membership"] = raw_mb
                                g["updated_at"] = now_iso
                        save_group_targets(scan_links_file, existing)
                    self._set_scan_buttons_state("normal")
                    scan_logger.info("✅ Hoàn tất quét thông tin nhóm (đã lưu vào links.json).")
                    messagebox.showinfo("Thành Công", f"Đã quét và lưu thông tin cho {len(urls_to_scan)} nhóm vào links.json thành công!")

                if hasattr(self, "_ui_call"):
                    self._ui_call(_finish)
                else:
                    self.after(0, _finish)
            except Exception as err:
                scan_logger.error("Lỗi khi quét thông tin nhóm: %s", err)
                if hasattr(self, "_ui_call"):
                    self._ui_call(lambda: self._set_scan_buttons_state("normal"))
                else:
                    self.after(0, lambda: self._set_scan_buttons_state("normal"))

        if hasattr(self, "dispatcher"):
            self.dispatcher.submit_job(
                name=f"Quét info nhóm ({len(urls_to_scan)})",
                job_type="SCAN_META",
                target_fn=_run_scan,
                total_steps=len(urls_to_scan),
                account_id=acc_id,
            )
        else:
            t = threading.Thread(target=_run_scan, daemon=True, name=f"GroupMetaScanner-{acc_id}")
            t.start()
