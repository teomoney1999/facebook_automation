"""
Background minimization, floating mini-bar, system tray icon, and window exit lifecycle mixin.
"""

from __future__ import annotations

import logging
import sys
import threading

from gui.tk_compat import messagebox, tk


class TrayLifecycleMixin:
    """Mixin managing background minimization, floating mini-bar, system tray, and graceful close."""

    def _hide_to_background(self):
        """Hides the main window to run silently in the background."""
        self.withdraw()
        self.logger.info("🕶️ Đã ẩn giao diện Facebook Bot xuống nền. Bấm vào nút nổi hoặc icon ứng dụng ở thanh Dock/Taskbar để mở lại.")
        tray_created = self._setup_tray_icon()
        if not tray_created:
            self._show_floating_mini_bar()

    def _restore_from_background(self, *args):
        """Restores the main window from background."""
        if hasattr(self, "mini_floating_bar") and self.mini_floating_bar:
            try:
                self.mini_floating_bar.destroy()
            except Exception:
                pass
            self.mini_floating_bar = None
        if hasattr(self, "tray_icon") and self.tray_icon:
            try:
                self.tray_icon.stop()
                self.tray_icon = None
            except Exception:
                pass
        self.deiconify()
        self.lift()
        self.focus_force()
        self.logger.info("🖥️ Đã khôi phục giao diện Facebook Bot từ chế độ chạy ngầm.")

    def _show_floating_mini_bar(self):
        """Displays a compact, movable floating mini widget to restore the app anytime."""
        if hasattr(self, "mini_floating_bar") and self.mini_floating_bar:
            return

        try:
            mini = tk.Toplevel(self)
            mini.title("Facebook Bot - Running")
            mini.overrideredirect(True)
            mini.attributes("-topmost", True)

            # Bottom-right screen placement
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            w, h = 270, 44
            x = max(10, sw - w - 24)
            y = max(10, sh - h - 60)
            mini.geometry(f"{w}x{h}+{x}+{y}")

            drag_data = {"x": 0, "y": 0}
            def _start_drag(evt):
                drag_data["x"] = evt.x
                drag_data["y"] = evt.y
            def _on_drag(evt):
                new_x = mini.winfo_x() + (evt.x - drag_data["x"])
                new_y = mini.winfo_y() + (evt.y - drag_data["y"])
                mini.geometry(f"+{new_x}+{new_y}")

            frame = tk.Frame(mini, bg="#18191a", highlightthickness=1, highlightbackground="#1877f2")
            frame.pack(fill="both", expand=True)
            frame.bind("<Button-1>", _start_drag)
            frame.bind("<B1-Motion>", _on_drag)

            lbl = tk.Label(
                frame,
                text="🤖 FB Bot (Chạy ngầm)",
                bg="#18191a",
                fg="#42b72a",
                font=("Arial", 9, "bold"),
                cursor="fleur",
            )
            lbl.pack(side="left", padx=(10, 4), pady=8)
            lbl.bind("<Button-1>", _start_drag)
            lbl.bind("<B1-Motion>", _on_drag)

            btn_restore = tk.Button(
                frame,
                text="🖥️ Mở lại",
                command=self._restore_from_background,
                bg="#1877f2",
                fg="white",
                activebackground="#166fe5",
                activeforeground="white",
                relief="flat",
                font=("Arial", 9, "bold"),
                padx=8,
                pady=2,
                cursor="hand2",
            )
            btn_restore.pack(side="right", padx=(4, 10), pady=6)

            self.mini_floating_bar = mini
        except Exception as e:
            self.logger.debug("Không thể tạo floating mini bar: %s", e)
            self.mini_floating_bar = None

    def _setup_tray_icon(self) -> bool:
        """Sets up a system tray icon if pystray and PIL are available. Returns True if active."""
        try:
            import pystray
            from PIL import Image, ImageDraw

            icon_img = None
            icon_path = self.repo_dir / "images" / "icon.png"
            if icon_path.exists():
                try:
                    icon_img = Image.open(str(icon_path))
                except Exception:
                    pass

            if icon_img is None:
                icon_img = Image.new("RGBA", (64, 64), color=(0, 0, 0, 0))
                draw = ImageDraw.Draw(icon_img)
                draw.ellipse((4, 4, 60, 60), fill=(24, 119, 242))
                draw.text((26, 16), "F", fill=(255, 255, 255))

            menu = pystray.Menu(
                pystray.MenuItem("🖥️ Mở Giao Diện", lambda icon, item: self._ui_call(self._restore_from_background)),
                pystray.MenuItem(
                    "📊 Trạng Thái",
                    pystray.Menu(
                        pystray.MenuItem(
                            lambda text: "Đang Chạy" if ((hasattr(self, "dispatcher") and self.dispatcher.is_running) or (self.worker_thread and self.worker_thread.is_alive())) else "Đang Nghỉ",
                            None,
                            enabled=False,
                        )
                    ),
                ),
                pystray.MenuItem("🛑 Dừng Bot", lambda icon, item: self._ui_call(self._stop_bot_flow)),
                pystray.MenuItem("🚪 Thoát Hoàn Toàn", lambda icon, item: self._ui_call(self._force_exit)),
            )
            self.tray_icon = pystray.Icon("FacebookBot", icon_img, "Facebook Automation Bot", menu)
            threading.Thread(target=self.tray_icon.run, daemon=True, name="SystemTrayThread").start()
            return True
        except Exception as e:
            self.logger.debug("System tray (pystray) không khả dụng: %s", e)
            self.tray_icon = None
            return False

    def _force_exit(self):
        """Force stops bot and closes application from tray."""
        self.stop_event.set()
        if isinstance(getattr(self, "account_stop_events", None), dict):
            for ev in self.account_stop_events.values():
                ev.set()
        if hasattr(self, "dispatcher"):
            self.dispatcher.cancel_all()
        if self.worker_thread and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=1.0)
        if hasattr(self, "tray_icon") and self.tray_icon:
            try:
                self.tray_icon.stop()
                self.tray_icon = None
            except Exception:
                pass
        self.destroy()
        sys.exit(0)

    def _on_closing(self):
        """Ensures safe teardown or prompt to minimize to background on window close."""
        is_busy = (hasattr(self, "dispatcher") and self.dispatcher.is_running) or (
            self.worker_thread and self.worker_thread.is_alive()
        )
        if is_busy:
            ans = messagebox.askyesnocancel(
                "Đóng Ứng Dụng",
                "Bot đang chạy các tác vụ nền!\n\n"
                "• Chọn [Yes]  : ẨN XUỐNG NỀN để bot tiếp tục chạy.\n"
                "• Chọn [No]   : DỪNG BOT và THOÁT hoàn toàn.\n"
                "• Chọn [Cancel]: Hủy thao tác (ở lại giao diện).",
            )
            if ans is None:
                # Cancel clicked: return to UI
                return
            elif ans is True:
                # Yes clicked: minimize to background
                self._hide_to_background()
                return

            # No clicked: stop bot and proceed to exit
            self.stop_event.set()
            if isinstance(getattr(self, "account_stop_events", None), dict):
                for ev in self.account_stop_events.values():
                    ev.set()
            if hasattr(self, "dispatcher"):
                self.dispatcher.cancel_all()
            if self.worker_thread and self.worker_thread.is_alive():
                self.worker_thread.join(timeout=2.0)

        if hasattr(self, "tray_icon") and self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass

        if hasattr(self, "queue_handler"):
            logging.getLogger().removeHandler(self.queue_handler)

        self.destroy()
