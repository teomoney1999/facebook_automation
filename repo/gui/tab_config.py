"""
Configuration tab (.env manager) mixin.
"""

from __future__ import annotations

from typing import Dict

from config import read_env_values
from gui.tk_compat import messagebox, tk, ttk
from services.account_manager import AccountManager


class ConfigTabMixin:
    """Mixin implementing Tab: Environment & System Configuration (.env)."""

    def _build_tab_config(self):
        """Constructs Configuration tab with form validation."""
        frame = ttk.Frame(self.tab_config, padding=15)
        frame.pack(fill="both", expand=True)

        hdr_row = ttk.Frame(frame)
        hdr_row.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 15))
        ttk.Label(hdr_row, text="Quản Lý Cấu Hình & Khóa Bảo Mật (.env)", style="Header.TLabel").pack(side="left")
        self.lbl_cfg_account = ttk.Label(
            hdr_row,
            text=f"👤 {getattr(self, 'active_account_id', 'default')}",
            font=("Arial", 10, "bold"),
            foreground="#1877f2",
        )
        self.lbl_cfg_account.pack(side="right")

        self.cfg_entries: Dict[str, ttk.Entry] = {}

        raw_env = read_env_values(self.env_file) if hasattr(self, "env_file") else {}
        init_email = raw_env.get("EMAIL", "") if raw_env else (self.config.email if getattr(self, "active_account_id", "default") == "default" else "")
        init_pwd = raw_env.get("PASSWORD", "") if raw_env else (self.config.password if getattr(self, "active_account_id", "default") == "default" else "")

        fields = [
            ("EMAIL", "Facebook Email / SĐT:", init_email, False),
            ("PASSWORD", "Facebook Mật khẩu:", init_pwd, True),
            ("MIN_DELAY_BETWEEN_POSTS", "Thời gian nghỉ tối thiểu khi đăng (s):", str(self.config.min_delay_between_posts), False),
            ("MAX_DELAY_BETWEEN_POSTS", "Thời gian nghỉ tối đa khi đăng (s):", str(self.config.max_delay_between_posts), False),
            ("MAX_POSTS_PER_RUN", "Số bài tối đa mỗi phiên:", str(self.config.max_posts_per_run), False),
            ("JOIN_DELAY_MIN", "Giãn cách tối thiểu khi tham gia nhóm (s):", str(getattr(self.config, "join_delay_min", 15.0)), False),
            ("JOIN_DELAY_MAX", "Giãn cách tối đa khi tham gia nhóm (s):", str(getattr(self.config, "join_delay_max", 35.0)), False),
            ("JOIN_LIMIT", "Số nhóm tham gia tối đa mỗi ca:", str(getattr(self.config, "join_limit", 10)), False),
            ("COOLDOWN_HOURS", "Giờ giãn cách nhóm / Chặn (Cooldown):", str(self.config.cooldown_hours), False),
            ("DEBUG_PORT", "Cổng gỡ lỗi Chrome (Debug Port):", str(self.config.debug_port), False),
        ]

        for idx, (key, label_text, default_val, is_secret) in enumerate(fields, 1):
            lbl = ttk.Label(frame, text=label_text, font=("Arial", 10))
            lbl.grid(row=idx, column=0, sticky="w", pady=6, padx=(0, 10))

            entry = ttk.Entry(frame, width=45, show="*" if is_secret else "")
            entry.insert(0, default_val)
            entry.grid(row=idx, column=1, sticky="w", pady=6)
            self.cfg_entries[key] = entry

            if is_secret:
                show_btn = ttk.Checkbutton(
                    frame,
                    text="Hiện",
                    command=lambda e=entry: e.configure(show="" if e.cget("show") == "*" else "*"),
                )
                show_btn.grid(row=idx, column=2, sticky="w", padx=5)

        # Buttons Panel
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=len(fields) + 1, column=0, columnspan=3, pady=20, sticky="w")

        save_btn = ttk.Button(btn_frame, text="💾 Lưu Cấu Hình (.env)", style="Action.TButton", command=self._save_env_config)
        save_btn.pack(side="left", padx=(0, 10))

        reload_btn = ttk.Button(btn_frame, text="🔄 Tải Lại Từ File", command=self._reload_env_config)
        reload_btn.pack(side="left", padx=(0, 10))

    def _save_env_config(self):
        """Validates and persists fields into active account's .env file."""
        email = self.cfg_entries["EMAIL"].get().strip()
        pwd = self.cfg_entries["PASSWORD"].get().strip()

        if not email or not pwd:
            messagebox.showerror("Lỗi Cấu Hình", "EMAIL và PASSWORD không được để trống!")
            return

        raw_port = self.cfg_entries["DEBUG_PORT"].get().strip()
        try:
            port_val = int(raw_port)
            if not (1024 <= port_val <= 65535):
                raise ValueError("Cổng phải từ 1024 đến 65535")
        except ValueError:
            messagebox.showerror("Lỗi Cấu Hình", f"DEBUG_PORT không hợp lệ: '{raw_port}' (phải là số nguyên 1024–65535).")
            return

        acct_mgr = getattr(self, "account_manager", None)
        acc_id = getattr(self, "active_account_id", "default")
        if isinstance(acct_mgr, AccountManager) and isinstance(acc_id, str):
            try:
                acct_mgr.update_account(acc_id, debug_port=port_val)
            except Exception as port_err:
                messagebox.showerror("Trùng Cổng Chrome", str(port_err))
                return

        existing_raw = read_env_values(self.env_file) if hasattr(self, "env_file") else {}
        lines = [
            f"# Facebook Automation Bot Configuration ({acc_id})",
            f"EMAIL={email}",
            f"PASSWORD={pwd}",
            f"MIN_DELAY_BETWEEN_POSTS={self.cfg_entries['MIN_DELAY_BETWEEN_POSTS'].get().strip()}",
            f"MAX_DELAY_BETWEEN_POSTS={self.cfg_entries['MAX_DELAY_BETWEEN_POSTS'].get().strip()}",
            f"MAX_POSTS_PER_RUN={self.cfg_entries['MAX_POSTS_PER_RUN'].get().strip()}",
            f"JOIN_DELAY_MIN={self.cfg_entries['JOIN_DELAY_MIN'].get().strip()}",
            f"JOIN_DELAY_MAX={self.cfg_entries['JOIN_DELAY_MAX'].get().strip()}",
            f"JOIN_LIMIT={self.cfg_entries['JOIN_LIMIT'].get().strip()}",
            f"COOLDOWN_HOURS={self.cfg_entries['COOLDOWN_HOURS'].get().strip()}",
            f"DEBUG_PORT={port_val}",
        ]
        for extra_key in ("HEADLESS", "HEADLESS_MODE", "STRIP_NEWLINES", "UPDATE_CHECK_URL", "SELECTORS_REMOTE_URL"):
            if extra_key in existing_raw:
                lines.append(f"{extra_key}={existing_raw[extra_key]}")

        try:
            self.env_file.parent.mkdir(parents=True, exist_ok=True)
            self.env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self._load_config_state()
            if hasattr(self, "_refresh_account_selector"):
                self._refresh_account_selector()
            if hasattr(self, "_refresh_accounts_panel"):
                self._refresh_accounts_panel()
            messagebox.showinfo("Thành Công", "Đã lưu cấu hình .env thành công!")
            self.logger.info("✅ Cấu hình .env [%s] đã được cập nhật thành công từ Desktop GUI.", acc_id)
        except Exception as err:
            messagebox.showerror("Lỗi Ghi File", f"Không thể lưu file .env: {err}")

    def _reload_env_config(self, silent: bool = False):
        """Reloads inputs from active account's .env file."""
        self._load_config_state()
        raw_env = read_env_values(self.env_file) if hasattr(self, "env_file") else {}
        email_val = raw_env.get("EMAIL", "").strip()
        pwd_val = raw_env.get("PASSWORD", "").strip()
        if not raw_env and getattr(self, "active_account_id", "default") == "default":
            email_val = self.config.email
            pwd_val = self.config.password

        if hasattr(self, "lbl_cfg_account"):
            acc_id = getattr(self, "active_account_id", "default")
            self.lbl_cfg_account.config(text=f"👤 {acc_id}")

        self.cfg_entries["EMAIL"].delete(0, tk.END)
        self.cfg_entries["EMAIL"].insert(0, email_val)
        self.cfg_entries["PASSWORD"].delete(0, tk.END)
        self.cfg_entries["PASSWORD"].insert(0, pwd_val)
        self.cfg_entries["MIN_DELAY_BETWEEN_POSTS"].delete(0, tk.END)
        self.cfg_entries["MIN_DELAY_BETWEEN_POSTS"].insert(0, str(self.config.min_delay_between_posts))
        self.cfg_entries["MAX_DELAY_BETWEEN_POSTS"].delete(0, tk.END)
        self.cfg_entries["MAX_DELAY_BETWEEN_POSTS"].insert(0, str(self.config.max_delay_between_posts))
        self.cfg_entries["MAX_POSTS_PER_RUN"].delete(0, tk.END)
        self.cfg_entries["MAX_POSTS_PER_RUN"].insert(0, str(self.config.max_posts_per_run))
        if "JOIN_DELAY_MIN" in self.cfg_entries:
            self.cfg_entries["JOIN_DELAY_MIN"].delete(0, tk.END)
            self.cfg_entries["JOIN_DELAY_MIN"].insert(0, str(getattr(self.config, "join_delay_min", 15.0)))
        if "JOIN_DELAY_MAX" in self.cfg_entries:
            self.cfg_entries["JOIN_DELAY_MAX"].delete(0, tk.END)
            self.cfg_entries["JOIN_DELAY_MAX"].insert(0, str(getattr(self.config, "join_delay_max", 35.0)))
        if "JOIN_LIMIT" in self.cfg_entries:
            self.cfg_entries["JOIN_LIMIT"].delete(0, tk.END)
            self.cfg_entries["JOIN_LIMIT"].insert(0, str(getattr(self.config, "join_limit", 10)))
        self.cfg_entries["COOLDOWN_HOURS"].delete(0, tk.END)
        self.cfg_entries["COOLDOWN_HOURS"].insert(0, str(self.config.cooldown_hours))
        self.cfg_entries["DEBUG_PORT"].delete(0, tk.END)
        self.cfg_entries["DEBUG_PORT"].insert(0, str(self.config.debug_port))
        if not silent:
            messagebox.showinfo("Nạp Lại", "Đã nạp lại cấu hình từ file .env.")
