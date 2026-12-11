"""
Main Desktop GUI shell (FacebookBotGUI) and run_gui entrypoint.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import queue
import sys
import threading
from typing import Any, Dict, List, Optional

from config import BotConfig, get_default_env_path
from gui.drafts_panel import DraftsPanelMixin
from gui.orchestrator import BotOrchestratorMixin
from gui.tab_config import ConfigTabMixin
from gui.tab_content import ContentTabMixin
from gui.tab_dashboard import DashboardTabMixin
from gui.tab_history import HistoryTabMixin
from gui.tk_compat import REPO_DIR, TKINTER_AVAILABLE, messagebox, tk, ttk
from gui.tray_lifecycle import TrayLifecycleMixin
from gui.updater import UpdaterMixin
from gui.worker import BotWorkerThread, QueueLogHandler
from helpers.logger import setup_logger
from services.account_manager import AccountManager, DEFAULT_ACCOUNT_ID
from services.job_dispatcher import JobDispatcher
from services.posting_plan import PostItem


class FacebookBotGUI(
    UpdaterMixin,
    ConfigTabMixin,
    HistoryTabMixin,
    ContentTabMixin,
    DraftsPanelMixin,
    DashboardTabMixin,
    BotOrchestratorMixin,
    TrayLifecycleMixin,
    tk.Tk if tk else object,
):
    """Enterprise Desktop GUI for Facebook Automation Bot."""

    def __init__(self, config_path: Optional[str] = None):
        if not TKINTER_AVAILABLE:
            raise RuntimeError("Tkinter is not available in the current Python environment.")
        super().__init__()
        self.title("Facebook Automation Bot - Enterprise Edition")
        self.geometry("980x720")
        self.minsize(880, 620)

        self.repo_dir = REPO_DIR
        self.env_file = Path(config_path).resolve() if config_path else get_default_env_path(base_dir=self.repo_dir)
        self.active_account_id: str = DEFAULT_ACCOUNT_ID

        # Threading & Control constructs
        self._after_ids: set[str] = set()
        self._is_destroyed: bool = False
        self.log_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: Optional[BotWorkerThread] = None
        self.account_stop_events: Dict[str, threading.Event] = {}
        self.account_workers: Dict[str, threading.Thread] = {}
        self.account_run_states: Dict[str, Dict[str, Any]] = {}

        # Setup Logging with QueueHandler
        log_dir = self.env_file.parent / "logs" if self.env_file.parent != self.repo_dir else (self.repo_dir / "logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        self.logger = setup_logger("FacebookBotGUI", str(log_dir / "bot.log"))
        self.queue_handler = QueueLogHandler(self.log_queue)
        self.queue_handler.setFormatter(
            logging.Formatter("[%(asctime)s] [%(levelname)-8s] %(message)s", datefmt="%H:%M:%S")
        )
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        root_logger.addHandler(self.queue_handler)

        # Load Configuration & Account Registry (User Workspaces)
        self._load_config_state()
        self.account_manager = AccountManager(data_dir=self.config.data_dir, base_dir=self.repo_dir)
        if config_path is None:
            saved_active = self.account_manager.get_active_account_id()
            if saved_active != DEFAULT_ACCOUNT_ID:
                try:
                    acc = self.account_manager.get_account(saved_active)
                    self.active_account_id = acc.id
                    self.env_file = acc.env_file
                    self._load_config_state()
                except Exception:
                    self.active_account_id = DEFAULT_ACCOUNT_ID

        self.links_file = self.config.json_dir / "links.json"
        self.posts_file = self.config.json_dir / "posts.json"
        self.history_file = self.config.json_dir / "history.json"
        self.groups_meta_file = self.config.json_dir / "groups_meta.json"
        self.posts: List[PostItem] = []
        self.active_draft_idx: int = 0
        self.tray_icon = None
        self.mini_floating_bar = None
        self.var_headless = tk.BooleanVar(value=getattr(self.config, "headless", False))
        self._all_groups_cache: list = []

        # Initialize Multi-Task Job Dispatcher (Per-Account Parallel Lanes)
        self.dispatcher = JobDispatcher(logger=self.logger)
        self.dispatcher.add_listener(lambda job: self._ui_call(lambda j=job: self._on_dispatcher_job_update(j)))

        # Setup UI Visuals
        self._setup_styles()
        self._create_widgets()

        # Bind Window Close Event and macOS Dock click
        self.protocol("WM_DELETE_WINDOW", self._on_closing)
        try:
            self.createcommand("::tk::mac::ReopenApplication", self._restore_from_background)
        except Exception:
            pass

        # Start Log Polling Loop, Selector Hot-Patch and Binary Update Check
        self._schedule_after(100, self._process_log_queue)
        self._schedule_after(3000, self._check_hotpatch_selectors)
        self._schedule_after(5000, lambda: self._on_check_update_clicked(silent=True))

    def _schedule_after(self, delay_ms: int, callback) -> Optional[str]:
        """Schedules a Tk timer and tracks its ID so destroy() can cancel it cleanly."""
        if getattr(self, "_is_destroyed", False) is True:
            return None

        aid_holder: List[Optional[str]] = [None]

        def _wrapped():
            aid = aid_holder[0]
            if aid and hasattr(self, "_after_ids"):
                self._after_ids.discard(aid)
            if getattr(self, "_is_destroyed", False) is True:
                return
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            callback()

        try:
            aid = self.after(delay_ms, _wrapped)
            aid_holder[0] = aid
            if hasattr(self, "_after_ids") and aid:
                self._after_ids.add(aid)
            return aid
        except Exception:
            return None

    def destroy(self):
        """Cancels tracked Tk timers, removes root QueueLogHandler, and destroys root window."""
        self._is_destroyed = True
        for aid in list(getattr(self, "_after_ids", ())):
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        if hasattr(self, "_after_ids"):
            self._after_ids.clear()
        if hasattr(self, "queue_handler"):
            logging.getLogger().removeHandler(self.queue_handler)
        if hasattr(self, "mini_floating_bar") and self.mini_floating_bar:
            try:
                self.mini_floating_bar.destroy()
            except Exception:
                pass
            self.mini_floating_bar = None
        if hasattr(self, "tray_icon") and self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        super().destroy()

    def _check_hotpatch_selectors(self):
        """Asynchronously syncs DOM selectors from cloud if SELECTORS_REMOTE_URL is set."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        def _worker():
            url = getattr(self.config, "selectors_remote_url", "") or os.environ.get("SELECTORS_REMOTE_URL", "").strip()
            if not url:
                return
            try:
                from services.selector_sync import sync_selectors
                sel_path = getattr(self.config, "selectors_file", self.config.json_dir / "selectors.json")
                if sync_selectors(url, sel_path, custom_logger=self.logger):
                    self.logger.info("⚡ Giao diện đã tự động cập nhật bộ chọn Facebook DOM mới nhất từ cloud.")
            except Exception as err:
                self.logger.debug("Lỗi khi kiểm tra hot-patch selectors: %s", err)

        threading.Thread(target=_worker, daemon=True, name="SelectorSyncWorker").start()

    def _setup_styles(self):
        """Configures ttk styles for clean visual appearance."""
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TNotebook.Tab", font=("Arial", 11, "bold"), padding=[12, 6])
        style.configure("Header.TLabel", font=("Arial", 13, "bold"))
        style.configure("SubHeader.TLabel", font=("Arial", 10, "italic"))
        style.configure("Action.TButton", font=("Arial", 10, "bold"), padding=6)
        style.configure("Danger.TButton", font=("Arial", 10, "bold"), foreground="red", padding=6)

    def _load_config_state(self):
        """Loads configuration for the active user workspace or sets safe defaults."""
        acc_id = getattr(self, "active_account_id", DEFAULT_ACCOUNT_ID)
        acct_mgr = getattr(self, "account_manager", None)
        try:
            if isinstance(acct_mgr, AccountManager) and acc_id != DEFAULT_ACCOUNT_ID:
                self.config = acct_mgr.resolve_bot_config(acc_id, validate_credentials=False)
            elif isinstance(acct_mgr, AccountManager):
                acc = acct_mgr.get_account(DEFAULT_ACCOUNT_ID)
                self.config = BotConfig.from_env(
                    str(self.env_file),
                    validate_credentials=False,
                    data_dir=acct_mgr.data_dir,
                    account_id=acc.id,
                    account_dir=acc.account_dir,
                )
            else:
                self.config = BotConfig.from_env(str(self.env_file), validate_credentials=False)
        except Exception as err:
            self.logger.warning("Không thể nạp hoàn chỉnh .env: %s", err)
            self.config = BotConfig(
                account_id=acc_id if isinstance(acc_id, str) else DEFAULT_ACCOUNT_ID,
                email="user@example.com",
                password="password",
                base_dir=self.repo_dir,
            )

    def _create_widgets(self):
        """Constructs top user workspace switcher, tabbed interface, and bottom status footer."""
        # Top User Switcher Bar (Cách B: Quản lý tài khoản như quản lý người dùng)
        self.user_bar_frame = ttk.Frame(self, padding=(10, 6, 10, 0))
        self.user_bar_frame.pack(side="top", fill="x")

        ttk.Label(self.user_bar_frame, text="👤 Người dùng:", font=("Arial", 10, "bold")).pack(side="left", padx=(0, 6))
        self.cbo_active_account = ttk.Combobox(self.user_bar_frame, state="readonly", width=28)
        self.cbo_active_account.pack(side="left", padx=(0, 6))
        self.cbo_active_account.bind("<<ComboboxSelected>>", self._on_account_combobox_selected)

        ttk.Button(
            self.user_bar_frame,
            text="➕ Thêm Người Dùng",
            command=self._open_add_account_dialog,
        ).pack(side="left", padx=2)
        ttk.Button(
            self.user_bar_frame,
            text="✏️ Đổi Tên",
            command=self._rename_active_account,
        ).pack(side="left", padx=2)
        self.btn_delete_account = ttk.Button(
            self.user_bar_frame,
            text="❌ Xóa",
            command=self._delete_active_account,
        )
        self.btn_delete_account.pack(side="left", padx=2)

        self.lbl_account_meta = ttk.Label(
            self.user_bar_frame,
            text="",
            font=("Arial", 9, "italic"),
            foreground="#555555",
        )
        self.lbl_account_meta.pack(side="right")

        # Bottom footer bar with version and update check
        self.footer_frame = ttk.Frame(self, padding=(10, 4))
        self.footer_frame.pack(side="bottom", fill="x")

        ver_text = f"Facebook Automation Bot v{getattr(self.config, 'app_version', '2.0.0')}"
        self.version_lbl = ttk.Label(self.footer_frame, text=ver_text, font=("Arial", 9, "bold"))
        self.version_lbl.pack(side="left")

        self.update_status_lbl = ttk.Label(self.footer_frame, text="", font=("Arial", 9, "italic"), foreground="gray")
        self.update_status_lbl.pack(side="left", padx=15)

        self.btn_check_update = ttk.Button(self.footer_frame, text="🔄 Kiểm tra cập nhật", command=self._on_check_update_clicked)
        self.btn_check_update.pack(side="right")

        self.btn_hide_bg_footer = ttk.Button(self.footer_frame, text="🕶️ ẨN XUỐNG NỀN", command=self._hide_to_background)
        self.btn_hide_bg_footer.pack(side="right", padx=5)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(6, 4))

        # Tabs (keep 4 tabs per UI contract)
        self.tab_config = ttk.Frame(self.notebook)
        self.tab_content = ttk.Frame(self.notebook)
        self.tab_history = ttk.Frame(self.notebook)
        self.tab_dashboard = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_dashboard, text="📊 Live Dashboard & Logs")
        self.notebook.add(self.tab_history, text="📋 Tổng Kết Theo Lần Đăng")
        self.notebook.add(self.tab_content, text="📝 Nội Dung & Danh Sách Nhóm")
        self.notebook.add(self.tab_config, text="⚙️ Cấu Hình Hệ Thống (.env)")

        self._build_tab_dashboard()
        self._build_tab_history()
        self._build_tab_content()
        self._build_tab_config()
        self._refresh_account_selector()

    def _refresh_account_selector(self):
        """Synchronizes top user dropdown and active workspace badge."""
        if not hasattr(self, "cbo_active_account"):
            return
        accounts = self.account_manager.list_accounts()
        self._account_combo_map: Dict[str, str] = {}
        values: List[str] = []
        active_label = ""

        for acc in accounts:
            lbl = f"{acc.name} ({acc.id})"
            self._account_combo_map[lbl] = acc.id
            values.append(lbl)
            if acc.id == self.active_account_id:
                active_label = lbl

        self.cbo_active_account["values"] = values
        if active_label:
            self.cbo_active_account.set(active_label)
        elif values:
            self.cbo_active_account.set(values[0])

        if hasattr(self, "btn_delete_account"):
            state = "disabled" if self.active_account_id == DEFAULT_ACCOUNT_ID else "normal"
            self.btn_delete_account.configure(state=state)

        if hasattr(self, "lbl_account_meta"):
            try:
                summary = self.account_manager.get_account_summary(self.active_account_id)
                sess_txt = "🔑 Đã lưu session" if summary["has_session"] else "⚠️ Chưa đăng nhập"
                self.lbl_account_meta.config(text=f"Port: {summary['debug_port']} | {sess_txt}")
            except Exception:
                self.lbl_account_meta.config(text="")

    def _on_account_combobox_selected(self, event=None):
        """Handles switching active user profile from the top dropdown."""
        label = self.cbo_active_account.get()
        target_id = getattr(self, "_account_combo_map", {}).get(label)
        if target_id and target_id != self.active_account_id:
            self._switch_active_account(target_id)

    def _switch_active_account(self, account_id: str):
        """Switches active user workspace and reloads Config, Groups, Drafts, History, and KPI cards."""
        try:
            acc = self.account_manager.set_active_account(account_id)
        except Exception as err:
            messagebox.showerror("Lỗi Chuyển Tài Khoản", str(err))
            return

        self.active_account_id = acc.id
        self.env_file = acc.env_file
        self._load_config_state()

        self.links_file = self.config.json_dir / "links.json"
        self.posts_file = self.config.json_dir / "posts.json"
        self.history_file = self.config.json_dir / "history.json"
        self.groups_meta_file = self.config.json_dir / "groups_meta.json"
        self.active_draft_idx = 0

        if hasattr(self, "var_headless"):
            self.var_headless.set(getattr(self.config, "headless", False))
        if hasattr(self, "spn_batch"):
            self.spn_batch.set(self.config.max_posts_per_run)
        if hasattr(self, "entry_join_min"):
            self.entry_join_min.set(str(getattr(self.config, "join_delay_min", 15.0)))
        if hasattr(self, "entry_join_max"):
            self.entry_join_max.set(str(getattr(self.config, "join_delay_max", 35.0)))
        if hasattr(self, "entry_join_limit"):
            self.entry_join_limit.set(str(getattr(self.config, "join_limit", 10)))

        if hasattr(self, "cfg_entries"):
            self._reload_env_config(silent=True)
        if hasattr(self, "tree_groups"):
            self._load_groups_and_posts()
        if hasattr(self, "tree_history"):
            if hasattr(self, "cbo_history_account"):
                self.cbo_history_account.set("👤 Tài khoản hiện tại")
            self._refresh_history_tab()
        if hasattr(self, "card_cooldown"):
            self._refresh_kpi_cards()

        self._refresh_account_selector()
        if hasattr(self, "_refresh_accounts_panel"):
            self._refresh_accounts_panel()
        self.logger.info("👤 Đã chuyển sang workspace người dùng: %s (%s)", acc.name, acc.id)

    def _open_add_account_dialog(self):
        """Modal dialog to create a new isolated Facebook user workspace."""
        dialog = tk.Toplevel(self)
        dialog.title("➕ Thêm Người Dùng Facebook Mới")
        dialog.geometry("440x290")
        dialog.resizable(False, False)
        dialog.transient(self)

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Tên người dùng (hiển thị):", font=("Arial", 9, "bold")).grid(row=0, column=0, sticky="w", pady=5)
        ent_name = ttk.Entry(frame, width=30)
        ent_name.grid(row=0, column=1, sticky="ew", pady=5)
        ent_name.focus()

        ttk.Label(frame, text="Facebook Email / SĐT:", font=("Arial", 9)).grid(row=1, column=0, sticky="w", pady=5)
        ent_email = ttk.Entry(frame, width=30)
        ent_email.grid(row=1, column=1, sticky="ew", pady=5)

        ttk.Label(frame, text="Mật khẩu Facebook:", font=("Arial", 9)).grid(row=2, column=0, sticky="w", pady=5)
        ent_pwd = ttk.Entry(frame, width=30, show="*")
        ent_pwd.grid(row=2, column=1, sticky="ew", pady=5)

        next_port = self.account_manager.allocate_debug_port()
        ttk.Label(frame, text="Chrome Debug Port:", font=("Arial", 9)).grid(row=3, column=0, sticky="w", pady=5)
        ent_port = ttk.Entry(frame, width=12)
        ent_port.insert(0, str(next_port))
        ent_port.grid(row=3, column=1, sticky="w", pady=5)

        var_copy = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            frame,
            text="Sao chép danh sách nhóm & bài mẫu từ tài khoản hiện tại",
            variable=var_copy,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 12))

        frame.columnconfigure(1, weight=1)

        def _create():
            name = ent_name.get().strip()
            email = ent_email.get().strip()
            pwd = ent_pwd.get().strip()
            try:
                port = int(ent_port.get().strip())
            except ValueError:
                messagebox.showerror("Lỗi", "Debug Port phải là số nguyên (1024–65535).", parent=dialog)
                return
            try:
                copy_src = self.active_account_id if var_copy.get() else None
                new_acc = self.account_manager.create_account(
                    name=name,
                    email=email,
                    password=pwd,
                    debug_port=port,
                    copy_from_account_id=copy_src,
                )
            except Exception as err:
                messagebox.showerror("Không Thể Tạo Tài Khoản", str(err), parent=dialog)
                return

            dialog.destroy()
            self._switch_active_account(new_acc.id)
            messagebox.showinfo(
                "Thành Công",
                f"Đã tạo người dùng '{new_acc.name}' (ID: {new_acc.id}, Port: {new_acc.debug_port}).\n\n"
                "Mỗi người dùng có Chrome profile, bài viết, danh sách nhóm và lịch sử riêng biệt!",
            )

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=5, column=0, columnspan=2, sticky="e")
        ttk.Button(btn_row, text="Hủy", command=dialog.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btn_row, text="✅ Tạo Người Dùng", style="Action.TButton", command=_create).pack(side="right")

    def _rename_active_account(self):
        """Prompts for a new display name for the active user account."""
        curr = self.account_manager.get_account(self.active_account_id)
        dialog = tk.Toplevel(self)
        dialog.title("✏️ Đổi Tên Người Dùng")
        dialog.geometry("360x130")
        dialog.resizable(False, False)
        dialog.transient(self)

        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Tên hiển thị mới:", font=("Arial", 9, "bold")).pack(anchor="w")
        ent = ttk.Entry(frame, width=36)
        ent.insert(0, curr.name)
        ent.pack(fill="x", pady=8)
        ent.focus()

        def _save():
            new_name = ent.get().strip()
            if not new_name:
                messagebox.showwarning("Thiếu Tên", "Tên không được để trống.", parent=dialog)
                return
            self.account_manager.update_account(curr.id, name=new_name)
            dialog.destroy()
            self._refresh_account_selector()
            if hasattr(self, "_refresh_accounts_panel"):
                self._refresh_accounts_panel()

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill="x")
        ttk.Button(btn_row, text="Hủy", command=dialog.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btn_row, text="Lưu", style="Action.TButton", command=_save).pack(side="right")

    def _delete_active_account(self):
        """Deletes the currently active custom user workspace after confirmation."""
        if self.active_account_id == DEFAULT_ACCOUNT_ID:
            messagebox.showwarning("Không Thể Xóa", "Không thể xóa tài khoản mặc định ('default').")
            return
        if hasattr(self, "dispatcher") and self.dispatcher.is_account_running(self.active_account_id):
            messagebox.showwarning("Đang Chạy", "Vui lòng dừng tài khoản này trước khi xóa.")
            return

        acc = self.account_manager.get_account(self.active_account_id)
        if not messagebox.askyesno(
            "Xác Nhận Xóa Người Dùng",
            f"Bạn có chắc muốn xóa người dùng '{acc.name}' ({acc.id})?\n\n"
            "Toàn bộ Chrome profile, bài viết, nhóm và lịch sử riêng của người dùng này sẽ bị xóa vĩnh viễn.",
        ):
            return

        self.account_manager.delete_account(acc.id, purge_files=True)
        self._switch_active_account(DEFAULT_ACCOUNT_ID)
        messagebox.showinfo("Đã Xóa", f"Đã xóa người dùng '{acc.name}'.")


def run_gui(config_path: Optional[str] = None):
    """Entry point for Desktop GUI."""
    if not TKINTER_AVAILABLE:
        print("❌ Lỗi: Môi trường Python này chưa có thư viện Tkinter (_tkinter).")
        print("👉 Hướng dẫn: Khởi chạy với Python có Tkinter (ví dụ: python3.14 repo/app_ui.py hoặc cài python-tk).")
        sys.exit(1)
    app = FacebookBotGUI(config_path=config_path)
    app.mainloop()
