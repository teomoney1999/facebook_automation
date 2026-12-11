# PROGRESS.md - Trạng Thái Hệ Thống

Theo dõi tiến độ ngắn gọn theo [GEMINI.md](GEMINI.md).

## Tổng Quan Hiện Tại

- **Trạng thái:** Production-ready — Kiến trúc 5 tầng + Desktop GUI đa tài khoản + Đóng gói PyInstaller (`299/299` Unit Tests PASS).
- **Lệnh kiểm thử:** `./.venv/bin/python -m unittest discover -s repo/tests -p "test_*.py"`

## Các Module Đã Hoàn Thành

| Nhóm | Phạm vi chính | Tệp cốt lõi |
|---|---|---|
| **Core (M1–M5)** | `BotConfig` bất biến, `driver_manager` + CDP stealth + JS DOM text injection, `StateManager` (atomic write, cooldown 24h, sessions), `PostVerifier` + `CircuitBreaker`, `FacebookBot` + CLI (`main.py`, `ProcessLock`) | `repo/config.py`, `repo/browser/*`, `repo/services/*`, `repo/facebookbot.py`, `repo/main.py` |
| **Hardening & Media** | Chống báo `SUCCESS` giả (`UNKNOWN`), lưu khóa `ACTION_BLOCKED`, đính kèm ảnh, chọn duy nhất 1 bài đăng (`selected_draft`), quét & kiểm tra trạng thái thành viên + tự động gia nhập nhóm (`GroupMembershipVerifier`, `GroupJoiner`) | `repo/services/posting_plan.py`, `repo/services/group_*.py`, `repo/browser/dom_actions.py` |
| **Account Status** | Kiểm tra read-only Account Status & Support Inbox (`--check-account-status` & nút trên GUI) | `repo/services/account_status.py` |
| **Multi-Account** | Cô lập workspace theo người dùng (`accounts/<id>/`, cổng debug riêng, `bot.lock` riêng), chạy song song per-account lane trên GUI & subprocess trên CLI | `repo/services/account_manager.py`, `repo/services/job_dispatcher.py`, `repo/gui/app.py`, `repo/gui/orchestrator.py` |
| **Desktop GUI & Packaging** | 4 tab (`Dashboard`, `Lịch sử theo lần đăng`, `Nội dung & Nhóm`, `Cấu hình .env`), ẩn xuống nền/floating bar, auto-updater + hot-patch selectors, `facebook_bot.spec` (Win/macOS) | `repo/app_ui.py`, `repo/gui/*`, `facebook_bot.spec`, `docs/PACKAGING_GUIDE.md` |

## Thay Đổi Gần Nhất

- **Gỡ hoàn toàn Telegram** khỏi code, config, GUI, packaging, tests và docs.
- **Sửa lỗi khởi động & vòng đời GUI:** Khôi phục đầy đủ 6 hàm điều phối đa tài khoản trong `repo/gui/orchestrator.py`, theo dõi/hủy toàn bộ timer `after_cancel`, thêm guard `winfo_exists()` và dọn `queue_handler` ngay trong `destroy()`.
- **Tối ưu cấu trúc debug:** Gom luồng điều phối worker đơn/đa tài khoản trong `orchestrator.py` và bổ sung bản đồ module tiết kiệm token trong `GEMINI.md`.
