"""
Auto-updater modal dialog and GUI update check mixin.
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import threading

from gui.tk_compat import TKINTER_AVAILABLE, ScrolledText, messagebox, tk, ttk


class UpdateDialog(tk.Toplevel if tk else object):
    """Modal dialog displaying new version release notes and download progress."""

    def __init__(self, parent, update_info, logger=None):
        if not TKINTER_AVAILABLE:
            return
        super().__init__(parent)
        self.title("🚀 Cập Nhật Ứng Dụng Mới")
        self.geometry("520x400")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.update_info = update_info
        self.logger = logger
        self.is_downloading = False

        self._build_ui()

    def _build_ui(self):
        container = ttk.Frame(self, padding=16)
        container.pack(fill="both", expand=True)

        title_lbl = ttk.Label(
            container,
            text=f"✨ Đã có phiên bản mới: v{self.update_info.version}",
            font=("Arial", 13, "bold"),
            foreground="#0b6623",
        )
        title_lbl.pack(anchor="w", pady=(0, 4))

        if self.update_info.release_date:
            date_lbl = ttk.Label(
                container,
                text=f"Ngày phát hành: {self.update_info.release_date}",
                font=("Arial", 9, "italic"),
                foreground="gray",
            )
            date_lbl.pack(anchor="w", pady=(0, 10))

        # Changelog frame
        lbl_changelog = ttk.Label(container, text="Các tính năng mới & cải tiến:", font=("Arial", 10, "bold"))
        lbl_changelog.pack(anchor="w", pady=(4, 4))

        txt_frame = ttk.Frame(container)
        txt_frame.pack(fill="both", expand=True, pady=(0, 10))
        changelog_text = ScrolledText(txt_frame, height=7, wrap="word", font=("Arial", 10))
        changelog_text.pack(fill="both", expand=True)

        if self.update_info.changelog:
            for item in self.update_info.changelog:
                changelog_text.insert("end", f"• {item}\n")
        else:
            changelog_text.insert("end", "• Bản cập nhật cải thiện độ ổn định và sửa lỗi.\n")
        changelog_text.config(state="disabled")

        # Progress frame (hidden by default)
        self.prog_frame = ttk.Frame(container)
        self.progress_bar = ttk.Progressbar(self.prog_frame, mode="determinate")
        self.progress_bar.pack(fill="x", expand=True, side="left", padx=(0, 8))
        self.progress_lbl = ttk.Label(self.prog_frame, text="0%", font=("Arial", 9))
        self.progress_lbl.pack(side="right")

        # Buttons
        self.btn_frame = ttk.Frame(container)
        self.btn_frame.pack(fill="x", pady=(10, 0))

        self.btn_update = ttk.Button(
            self.btn_frame,
            text="⚡ Cập Nhật Ngay",
            style="Action.TButton",
            command=self._start_download,
        )
        self.btn_update.pack(side="right", padx=(8, 0))

        self.btn_close = ttk.Button(
            self.btn_frame,
            text="Để sau",
            command=self.destroy,
        )
        self.btn_close.pack(side="right")

    def _start_download(self):
        if self.is_downloading:
            return
        self.is_downloading = True
        self.btn_update.config(state="disabled")
        self.btn_close.config(state="disabled")
        self.prog_frame.pack(fill="x", pady=(4, 10))

        def _worker():
            dest_dir = Path(tempfile.gettempdir()) / "FacebookBotUpdates"
            dest_file = dest_dir / f"FacebookBotSetup-v{self.update_info.version}.exe"

            def _on_progress(downloaded, total):
                if total > 0:
                    pct = int((downloaded / total) * 100)
                    self.after(0, lambda: self._update_progress_ui(pct, downloaded, total))

            from services.updater import download_update

            success = download_update(
                download_url=self.update_info.download_url,
                dest_path=dest_file,
                expected_sha256=self.update_info.sha256 or None,
                progress_callback=_on_progress,
                custom_logger=self.logger,
            )

            if success:
                self.after(0, lambda: self._on_download_complete(dest_file))
            else:
                self.after(0, self._on_download_failed)

        threading.Thread(target=_worker, daemon=True, name="UpdateDownloadWorker").start()

    def _update_progress_ui(self, pct, downloaded, total):
        try:
            self.progress_bar["value"] = pct
            mb_down = downloaded / (1024 * 1024)
            mb_tot = total / (1024 * 1024)
            self.progress_lbl.config(text=f"{pct}% ({mb_down:.1f}/{mb_tot:.1f} MB)")
        except Exception:
            pass

    def _on_download_complete(self, installer_path):
        try:
            self.progress_lbl.config(text="100% - Đang khởi chạy nâng cấp...")
            messagebox.showinfo(
                "Khởi Chạy Cập Nhật",
                "Đã tải xong bộ cài mới. Ứng dụng sẽ tự động đóng và nâng cấp ngầm trong 5 giây.",
                parent=self,
            )
            from services.updater import launch_silent_installer
            launch_silent_installer(installer_path, exit_current=True, custom_logger=self.logger)
        except Exception as err:
            if self.logger:
                self.logger.error("Lỗi khi mở bộ cài đặt: %s", err)
            self._on_download_failed()

    def _on_download_failed(self):
        try:
            self.is_downloading = False
            self.btn_update.config(state="normal")
            self.btn_close.config(state="normal")
            messagebox.showerror(
                "Lỗi Cập Nhật",
                "Tải bộ cài đặt thất bại hoặc sai mã kiểm tra SHA-256. Vui lòng thử lại sau.",
                parent=self,
            )
        except Exception:
            pass


class UpdaterMixin:
    """Mixin handling asynchronous update checks and result presentation."""

    def _on_check_update_clicked(self, silent: bool = False):
        """Checks for software updates asynchronously."""
        if getattr(self, "_is_destroyed", False) is True:
            return
        update_url = getattr(self.config, "update_url", None) or os.environ.get("UPDATE_CHECK_URL", "").strip()
        if not update_url:
            if not silent:
                messagebox.showinfo(
                    "Cập Nhật Ứng Dụng",
                    f"Bạn đang sử dụng phiên bản v{getattr(self.config, 'app_version', '2.0.0')}.\n"
                    "Chưa cấu hình đường dẫn UPDATE_CHECK_URL trong .env.",
                )
            return

        try:
            self.btn_check_update.config(state="disabled")
            self.update_status_lbl.config(text="Đang kiểm tra cập nhật...")
        except Exception:
            pass

        def _worker():
            try:
                from services.updater import check_for_updates
                info = check_for_updates(
                    current_version=getattr(self.config, "app_version", "2.0.0"),
                    update_url=update_url,
                    custom_logger=self.logger,
                )
                if hasattr(self, "_ui_call"):
                    self._ui_call(lambda: self._handle_update_result(info, silent=silent))
                else:
                    self.after(0, lambda: self._handle_update_result(info, silent=silent))
            except Exception as err:
                self.logger.error("Lỗi kiểm tra cập nhật: %s", err)
                err_str = str(err)
                if hasattr(self, "_ui_call"):
                    self._ui_call(lambda: self._handle_update_result(None, error=err_str, silent=silent))
                else:
                    self.after(0, lambda: self._handle_update_result(None, error=err_str, silent=silent))

        threading.Thread(target=_worker, daemon=True, name="AppUpdateCheckWorker").start()

    def _handle_update_result(self, update_info, error=None, silent=False):
        if getattr(self, "_is_destroyed", False) is True:
            return
        try:
            self.btn_check_update.config(state="normal")
            self.update_status_lbl.config(text="")
        except Exception:
            pass

        if error:
            if not silent:
                messagebox.showwarning("Kiểm Tra Cập Nhật", f"Không thể kiểm tra cập nhật lúc này: {error}")
            return

        if update_info:
            self.logger.info("Phát hiện bản cập nhật mới v%s!", update_info.version)
            UpdateDialog(self, update_info, logger=self.logger)
        else:
            if not silent:
                messagebox.showinfo(
                    "Phiên Bản Mới Nhất",
                    f"Bạn đang ở phiên bản mới nhất (v{getattr(self.config, 'app_version', '2.0.0')}).",
                )
