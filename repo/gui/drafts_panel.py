"""
Post drafts & attached images editor panel mixin (right pane of Tab 3).
"""

from __future__ import annotations

import time
from typing import Optional

from gui.tk_compat import ScrolledText, filedialog, messagebox, tk, ttk
from services.posting_plan import PostItem, save_posts_collection


class DraftsPanelMixin:
    """Mixin managing multi-draft content, attached images, and posts.json persistence."""

    def _build_drafts_pane(self, paned: ttk.PanedWindow):
        """Constructs the right pane: Content & Drafts Editor."""
        right_frame = ttk.Frame(paned, padding=5)
        paned.add(right_frame, weight=1)

        # Header Frame: Title + Stats
        draft_hdr = ttk.Frame(right_frame)
        draft_hdr.pack(fill="x", pady=(0, 4))
        ttk.Label(draft_hdr, text="📝 Quản Lý Bản Nháp Bài Đăng (posts.json)", style="Header.TLabel").pack(side="left")
        self.lbl_draft_stats = ttk.Label(draft_hdr, text="1 bản nháp", font=("Arial", 9, "italic"))
        self.lbl_draft_stats.pack(side="right")

        # Draft Toolbar: Selector + Action buttons
        draft_toolbar = ttk.Frame(right_frame)
        draft_toolbar.pack(fill="x", pady=2)
        ttk.Label(draft_toolbar, text="Bản nháp:", font=("Arial", 9, "bold")).pack(side="left", padx=(0, 4))
        self.cbo_drafts = ttk.Combobox(draft_toolbar, state="readonly", width=22)
        self.cbo_drafts.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.cbo_drafts.bind("<<ComboboxSelected>>", self._on_draft_selected_from_combobox)

        ttk.Button(draft_toolbar, text="➕ Thêm", command=self._add_draft).pack(side="left", padx=2)
        ttk.Button(draft_toolbar, text="📋 Nhân Bản", command=self._duplicate_draft).pack(side="left", padx=2)
        ttk.Button(draft_toolbar, text="❌ Xóa", command=self._delete_draft).pack(side="left", padx=2)

        # Draft Properties: Name + Active Checkbox + Char counter
        draft_prop = ttk.Frame(right_frame)
        draft_prop.pack(fill="x", pady=3)
        ttk.Label(draft_prop, text="Tiêu đề:", font=("Arial", 9)).pack(side="left", padx=(0, 4))
        self.entry_draft_name = ttk.Entry(draft_prop, width=20)
        self.entry_draft_name.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.entry_draft_name.bind("<KeyRelease>", self._on_draft_name_changed)

        self.chk_draft_selected_var = tk.BooleanVar(value=True) if tk else None
        self.chk_draft_selected = ttk.Checkbutton(
            draft_prop,
            text="🔘 Chọn bài này để đăng",
            variable=self.chk_draft_selected_var,
            command=self._on_draft_selected_toggle,
        )
        self.chk_draft_selected.pack(side="left", padx=(0, 6))

        self.lbl_char_count = ttk.Label(draft_prop, text="Ký tự: 0", font=("Arial", 9, "italic"))
        self.lbl_char_count.pack(side="right")

        # Content Text Area
        self.txt_content = ScrolledText(right_frame, wrap="word", font=("Arial", 10), height=8)
        self.txt_content.pack(fill="both", expand=True, pady=3)
        self.txt_content.bind("<KeyRelease>", self._update_char_counter)

        # Attached Images Section
        img_section = ttk.LabelFrame(right_frame, text="📸 Ảnh Đính Kèm Của Bản Nháp (Images)", padding=5)
        img_section.pack(fill="x", pady=4)

        img_list_frame = ttk.Frame(img_section)
        img_list_frame.pack(fill="x", pady=2)

        self.lst_images = tk.Listbox(img_list_frame, height=3, font=("Arial", 9))
        img_scroll = ttk.Scrollbar(img_list_frame, orient="vertical", command=self.lst_images.yview)
        self.lst_images.config(yscrollcommand=img_scroll.set)
        self.lst_images.pack(side="left", fill="x", expand=True)
        img_scroll.pack(side="right", fill="y")

        img_btn_frame = ttk.Frame(img_section)
        img_btn_frame.pack(fill="x", pady=2)
        ttk.Button(img_btn_frame, text="➕ Thêm Ảnh...", command=self._add_images_prompt).pack(side="left", padx=2)
        ttk.Button(img_btn_frame, text="❌ Xóa Ảnh", command=self._remove_selected_image).pack(side="left", padx=2)
        ttk.Button(img_btn_frame, text="🧹 Xóa Tất Cả", command=self._clear_all_images).pack(side="left", padx=2)

        # Bottom Bar: Summary info + Save button
        content_btn_frame = ttk.Frame(right_frame)
        content_btn_frame.pack(fill="x", pady=5)
        self.lbl_drafts_summary = ttk.Label(content_btn_frame, text="Đã chọn: 1 / 1 bản nháp để đăng", font=("Arial", 9, "bold"))
        self.lbl_drafts_summary.pack(side="left", padx=2)
        ttk.Button(content_btn_frame, text="💾 Lưu Bản Nháp", style="Action.TButton", command=self._save_posts_file).pack(side="right")

    def _refresh_drafts_ui(self):
        """Refreshes combobox, status labels, and loads active draft into controls."""
        if not hasattr(self, "cbo_drafts") or not self.posts:
            return

        self.active_draft_idx = min(max(0, self.active_draft_idx), len(self.posts) - 1)
        self._load_active_draft_to_controls()
        self._update_draft_combobox_titles()

    def _load_active_draft_to_controls(self):
        """Loads the active draft data into entry, text, checkbox, and image listbox."""
        if not self.posts or self.active_draft_idx >= len(self.posts):
            return
        active_post = self.posts[self.active_draft_idx]

        if hasattr(self, "entry_draft_name"):
            self.entry_draft_name.delete(0, tk.END)
            self.entry_draft_name.insert(0, active_post.name)

        if hasattr(self, "chk_draft_selected_var") and self.chk_draft_selected_var is not None:
            self.chk_draft_selected_var.set(active_post.is_selected)

        self.txt_content.delete("1.0", tk.END)
        self.txt_content.insert("1.0", active_post.content)
        self._update_char_counter()

        self.lst_images.delete(0, tk.END)
        for img in active_post.images:
            self.lst_images.insert(tk.END, img)

    def _sync_active_draft_from_controls(self):
        """Syncs GUI controls back into current PostItem."""
        if not hasattr(self, "posts") or not self.posts or self.active_draft_idx >= len(self.posts):
            return
        curr = self.posts[self.active_draft_idx]
        if hasattr(self, "entry_draft_name"):
            name_val = self.entry_draft_name.get().strip()
            if name_val:
                curr.name = name_val
        if hasattr(self, "chk_draft_selected_var") and self.chk_draft_selected_var is not None:
            curr.is_selected = bool(self.chk_draft_selected_var.get())
        if hasattr(self, "txt_content"):
            curr.content = self.txt_content.get("1.0", "end-1c")
        if hasattr(self, "lst_images"):
            curr.images = list(self.lst_images.get(0, tk.END))
        curr.status = "ready" if (curr.content.strip() or curr.images) else "draft"

    def _update_draft_combobox_titles(self):
        """Updates combobox labels and summary counts."""
        if not hasattr(self, "posts") or not self.posts or not hasattr(self, "cbo_drafts"):
            return
        vals = []
        selected_post = None
        for idx, p in enumerate(self.posts, 1):
            if p.is_selected and selected_post is None:
                selected_post = p
            check_mark = "✓" if p.is_selected else " "
            status_text = "Sẵn sàng" if p.status == "ready" else "Nháp"
            vals.append(f"[{idx:02d}] {p.name} [{check_mark}] ({len(p.images)} ảnh) · {status_text}")

        self.cbo_drafts["values"] = vals
        if 0 <= self.active_draft_idx < len(vals):
            self.cbo_drafts.current(self.active_draft_idx)

        if hasattr(self, "lbl_drafts_summary"):
            if selected_post is not None:
                self.lbl_drafts_summary.config(
                    text=f"Đang chọn đăng (1/{len(self.posts)}): {selected_post.name}"
                )
            else:
                self.lbl_drafts_summary.config(
                    text=f"⚠️ Chưa chọn bài nào để đăng (0/{len(self.posts)})"
                )
        if hasattr(self, "lbl_draft_stats"):
            self.lbl_draft_stats.config(
                text=f"Bản nháp {self.active_draft_idx + 1} / {len(self.posts)}"
            )

    def _set_single_selected_draft(self, target_idx: Optional[int]):
        """Enforces exclusive single-post selection across all drafts."""
        for idx, post in enumerate(getattr(self, "posts", [])):
            post.is_selected = (target_idx is not None and idx == target_idx)

    def _on_draft_selected_from_combobox(self, event=None):
        """Handles switching drafts via combobox dropdown."""
        self._sync_active_draft_from_controls()
        new_idx = self.cbo_drafts.current()
        if 0 <= new_idx < len(self.posts):
            self.active_draft_idx = new_idx
            self._load_active_draft_to_controls()
            self._update_draft_combobox_titles()

    def _on_draft_selected_toggle(self):
        """Selects only the active draft for posting (exclusive) and persists immediately."""
        self._sync_active_draft_from_controls()
        if hasattr(self, "posts") and self.posts and 0 <= self.active_draft_idx < len(self.posts):
            if self.posts[self.active_draft_idx].is_selected:
                self._set_single_selected_draft(self.active_draft_idx)
            save_posts_collection(self.posts_file, self.posts)
        self._update_draft_combobox_titles()

    def _on_draft_name_changed(self, event=None):
        """Updates title in real time."""
        self._sync_active_draft_from_controls()
        self._update_draft_combobox_titles()

    def _add_draft(self):
        """Creates a brand new empty draft."""
        self._sync_active_draft_from_controls()
        has_selected = any(p.is_selected for p in self.posts)
        new_id = f"post_{int(time.time())}_{len(self.posts) + 1}"
        new_post = PostItem(
            id=new_id,
            name=f"Bản nháp {len(self.posts) + 1:02d}",
            content="",
            images=[],
            is_selected=not has_selected,
            status="draft",
        )
        self.posts.append(new_post)
        self.active_draft_idx = len(self.posts) - 1
        save_posts_collection(self.posts_file, self.posts)
        self._refresh_drafts_ui()
        self.logger.info("Đã tạo bản nháp mới: %s", new_post.name)

    def _duplicate_draft(self):
        """Duplicates the currently active draft."""
        self._sync_active_draft_from_controls()
        if not self.posts or self.active_draft_idx >= len(self.posts):
            return
        curr = self.posts[self.active_draft_idx]
        has_selected = any(p.is_selected for p in self.posts)
        new_id = f"post_{int(time.time())}_{len(self.posts) + 1}"
        dup_post = PostItem(
            id=new_id,
            name=f"{curr.name} (Bản sao)",
            content=curr.content,
            images=list(curr.images),
            is_selected=not has_selected,
            status=curr.status,
        )
        self.posts.append(dup_post)
        self.active_draft_idx = len(self.posts) - 1
        save_posts_collection(self.posts_file, self.posts)
        self._refresh_drafts_ui()
        self.logger.info("Đã nhân bản bài viết: %s -> %s", curr.name, dup_post.name)

    def _delete_draft(self):
        """Deletes the currently active draft."""
        if len(self.posts) <= 1:
            messagebox.showwarning("Cảnh Báo", "Cần giữ lại ít nhất một bản nháp bài viết.")
            return
        curr = self.posts[self.active_draft_idx]
        if not messagebox.askyesno("Xác Nhận Xóa", f"Bạn có chắc muốn xóa bản nháp '{curr.name}' không?"):
            return
        del self.posts[self.active_draft_idx]
        self.active_draft_idx = max(0, self.active_draft_idx - 1)
        if not any(p.is_selected for p in self.posts):
            self._set_single_selected_draft(self.active_draft_idx)
        save_posts_collection(self.posts_file, self.posts)
        self._refresh_drafts_ui()
        self.logger.info("Đã xóa bản nháp: %s", curr.name)

    def _add_images_prompt(self):
        """Prompt file dialog to select image files."""
        if not filedialog:
            return
        files = filedialog.askopenfilenames(
            title="Chọn tệp hình ảnh đính kèm",
            filetypes=[
                ("Hình ảnh", "*.jpg *.jpeg *.png *.webp *.heic *.bmp"),
                ("Tất cả tệp", "*.*"),
            ],
        )
        if files:
            current_imgs = set(self.lst_images.get(0, tk.END))
            for f in files:
                if f not in current_imgs:
                    self.lst_images.insert(tk.END, f)
            self._sync_active_draft_from_controls()
            self._update_draft_combobox_titles()
            self.logger.info("Đã thêm %d ảnh vào bản nháp hiện tại.", len(files))

    def _remove_selected_image(self):
        """Removes highlighted image from Listbox."""
        sel = self.lst_images.curselection()
        if not sel:
            messagebox.showinfo("Thông Báo", "Vui lòng chọn một ảnh để xóa.")
            return
        self.lst_images.delete(sel[0])
        self._sync_active_draft_from_controls()
        self._update_draft_combobox_titles()

    def _clear_all_images(self):
        """Clears all images from Listbox."""
        self.lst_images.delete(0, tk.END)
        self._sync_active_draft_from_controls()
        self._update_draft_combobox_titles()

    def _update_char_counter(self, event=None):
        """Updates character count label and syncs draft content."""
        text = self.txt_content.get("1.0", "end-1c")
        self.lbl_char_count.config(text=f"Ký tự: {len(text)}")
        if hasattr(self, "posts") and self.posts and 0 <= self.active_draft_idx < len(self.posts):
            self.posts[self.active_draft_idx].content = text
            self.posts[self.active_draft_idx].status = "ready" if (text.strip() or self.posts[self.active_draft_idx].images) else "draft"

    def _save_posts_file(self):
        """Persists all post drafts into posts.json with backward compatibility."""
        self._sync_active_draft_from_controls()
        if not hasattr(self, "posts") or not self.posts:
            content = self.txt_content.get("1.0", "end-1c") if hasattr(self, "txt_content") else ""
            images = list(self.lst_images.get(0, tk.END)) if hasattr(self, "lst_images") else []
            self.posts = [
                PostItem(
                    id="post_1",
                    name="Bản nháp 01",
                    content=content,
                    images=images,
                    is_selected=True,
                    status="ready" if (content.strip() or images) else "draft",
                )
            ]

        # Check if at least one post has content or images
        has_content_or_img = any(p.content.strip() or p.images for p in self.posts)
        if not has_content_or_img:
            messagebox.showwarning("Cảnh Báo", "Tất cả các bản nháp đều đang để trống nội dung và ảnh!")

        try:
            save_posts_collection(self.posts_file, self.posts)
            self._update_draft_combobox_titles()
            if hasattr(self, "_refresh_accounts_panel"):
                self._refresh_accounts_panel()
            messagebox.showinfo(
                "Đã Lưu",
                f"Đã lưu thành công {len(self.posts)} bản nháp vào posts.json!"
            )
            self.logger.info("Đã lưu %d bản nháp bài viết vào posts.json từ Desktop GUI.", len(self.posts))
        except Exception as err:
            messagebox.showerror("Lỗi Ghi File", f"Không thể lưu posts.json: {err}")
