# GEMINI.md — Facebook Automation Bot

## 1. Quy Trình Bắt Buộc
- **Xin phép trước khi làm (BẮT BUỘC):** Không tự ý code, sửa file, thêm tính năng hay giao subagent khi người dùng chưa xác nhận (`OK`, `Triển khai`, `Làm đi`).
- Trước mỗi task/thay đổi mới: trình bày ngắn gọn **Làm gì · Vì sao · Ưu điểm · Best practice**, rồi dừng chờ xác nhận.

## 2. Ràng Buộc Kỹ Thuật & Bảo Mật
- **Kiến trúc & Độ tin cậy:** Tách tầng Browser / Business / Config; dùng `Enum` (`PostStatus`); không nuốt lỗi (`except Exception: pass`); chỉ báo thành công sau khi xác minh thực tế.
- **Browser & DOM:** Giải phóng Chrome trong `with`/`finally`, dọn debug port & `SingletonLock` trước khi chạy; không ép dùng OS clipboard (`pyperclip`), ưu tiên JS DOM `insertText`.
- **Anti-ban & Observability:** Giữ jitter 45–90s, batch limit, cooldown 24h/nhóm, `CircuitBreaker` khi gặp Action Blocked; log qua `logging` (`logs/bot.log`), chụp ảnh vào `logs/screenshots/` khi lỗi DOM.
- **Bảo mật tuyệt đối:** Không hardcode credentials/đường dẫn tuyệt đối; **tuyệt đối không đọc** `.env`, `accounts/*/.env`, `FacebookBotProfile*`, `history.json` thật; duy trì `.env.example` và `.gitignore`.

## 3. Quy Tắc Tiết Kiệm Token
1. **Không spawn subagent** cho bug/sửa đổi đã khoanh vùng (≤2 file) — sửa trực tiếp tại agent chính.
2. **Grep trước, đọc đoạn sau:** File >200 dòng luôn `grep -n` (loại trừ `.venv`, `__pycache__`, `logs`, `FacebookBotProfile*`) rồi `read_file(StartLine, EndLine)`. Gom đọc/sửa độc lập vào cùng lượt; không đọc lại file chỉ để xác nhận `edit_file`.
3. **Chặn log rác khi chạy test:** Test hẹp trước, `discover` đúng **1 lần cuối**; luôn lọc output:
   `set -o pipefail; ./.venv/bin/python -m unittest <target> 2>&1 | tail -n 25` (chỉ đọc full output nếu fail).

## 4. Bản Đồ Module & Test
| File | Entry / Trách nhiệm | Test |
|---|---|---|
| `repo/config.py` | `BotConfig`, `from_env()`, `get_user_data_dir()` | `test_module1`, `test_multi_account_isolation` |
| `repo/facebookbot.py` | `FacebookBot`: `run`, `join_groups`, `login_interactive`, `logout` | `test_module5`, `test_group_join_orchestrator` |
| `repo/main.py` | CLI args (`--account`, `--accounts`, `--dry-run`, `--check-dom`, `--check-account-status`), `ProcessLock` | `test_module5`, `test_multi_account_execution` |
| `repo/services/account_manager.py` | `AccountManager`, `AccountProfile`, `accounts.json`, `debug_port` | `test_multi_account_isolation` |
| `repo/services/job_dispatcher.py` | `JobDispatcher` (parallel lanes), `JobItem`, `JobStatus` | `test_gui_task_manager`, `test_multi_account_execution` |
| `repo/services/posting_plan.py` | `PostItem`, `build_round_robin_plan`, `load/save_posts_collection` | `test_posting_plan` |
| `repo/services/state_manager.py` | `StateManager`, `history.json`, cooldown 24h, `sessions`, `account_blocked_until` | `test_module3`, `test_session_summary` |
| `repo/services/post_verifier.py`, `circuit_breaker.py` | `PostVerifier`, `PostStatus`, `CircuitBreaker` | `test_module4`, `test_production_hardening` |
| `repo/services/group_verifier.py`, `group_joiner.py` | `GroupMembershipVerifier`, `GroupJoiner` | `test_group_verifier`, `test_group_joiner` |
| `repo/services/account_status.py` | Read-only Account Status & Support Inbox | `test_account_status` |
| `repo/gui/app.py` | `FacebookBotGUI`, user switcher, `_schedule_after`, `destroy` | `test_multi_account_gui`, `test_gui` |
| `repo/gui/orchestrator.py` | `_ui_call`, `_launch_worker`, `_launch_accounts_batch`, `_submit_account_job`, login/logout | `test_multi_account_gui`, `test_gui_task_manager` |
| `repo/gui/tab_dashboard.py` | KPI cards, bảng đa tài khoản, Task Manager, `_process_log_queue` | `test_gui`, `test_multi_account_gui` |
| `repo/gui/tab_content.py`, `drafts_panel.py` | Danh sách nhóm, metadata nhóm, chọn duy nhất 1 bài (`selected_draft`) | `test_gui` |
| `repo/gui/tab_history.py` | Tổng kết phiên, lọc lỗi, đăng lại nhóm lỗi | `test_session_summary` |
| `repo/gui/tab_config.py`, `tray_lifecycle.py`, `updater.py` | `.env` UI, ẩn nền/tray, updater | `test_gui_background`, `test_gui_updater` |
| `repo/helpers/logger.py` | `setup_logger`, `get_account_logger`, `capture_screenshot` | `test_module1`, `test_multi_account_isolation` |
