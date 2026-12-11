"""
Facebook Automation Bot - Production CLI Entry Point.

Provides a unified command-line interface supporting normal execution,
dry-run simulations, DOM health canary scans, historical status inspection,
and dynamic runtime batch limits.
"""

import argparse
import dataclasses
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, List, Optional

# Ensure repo directory is in sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from config import BotConfig
from helpers.logger import get_account_logger, setup_logger
from facebookbot import FacebookBot
from browser.dom_inspector import DOMInspector
from browser.driver_manager import get_driver
from services.account_manager import AccountManager
from services.account_status import AccountRestrictionState, inspect_account_status
from services.selector_sync import sync_selectors
from services.state_manager import StateManager


class ProcessLock:
    """Advisory single-instance process lock per account workspace to prevent concurrent collisions."""

    def __init__(self, lock_file: Path):
        self.lock_file = Path(lock_file)
        self.fd = None
        self._lock_mode: Optional[str] = None

    def acquire(self) -> bool:
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            import fcntl
            self.fd = open(self.lock_file, "a+")
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.fd.seek(0)
            self.fd.truncate()
            self.fd.write(f"{os.getpid()}\n")
            self.fd.flush()
            self._lock_mode = "fcntl"
            return True
        except (IOError, OSError):
            if self.fd:
                try:
                    self.fd.close()
                except Exception:
                    pass
                self.fd = None
            return False
        except ImportError:
            try:
                import msvcrt
                self.fd = open(self.lock_file, "a+")
                self.fd.seek(0)
                self.fd.write(f"{os.getpid()}\n")
                self.fd.flush()
                self.fd.seek(0)
                msvcrt.locking(self.fd.fileno(), msvcrt.LK_NBLCK, 1)
                self._lock_mode = "msvcrt"
                return True
            except (IOError, OSError):
                if self.fd:
                    try:
                        self.fd.close()
                    except Exception:
                        pass
                    self.fd = None
                return False
            except ImportError:
                return True

    def release(self) -> None:
        if self.fd:
            try:
                if self._lock_mode == "fcntl":
                    import fcntl
                    fcntl.flock(self.fd, fcntl.LOCK_UN)
                elif self._lock_mode == "msvcrt":
                    import msvcrt
                    self.fd.seek(0)
                    msvcrt.locking(self.fd.fileno(), msvcrt.LK_UNLCK, 1)
                self.fd.close()
            except Exception:
                pass
            self.fd = None
            self._lock_mode = None


def check_positive_int(value: str) -> int:
    """Validate that command-line argument is a positive integer (> 0)."""
    try:
        ivalue = int(value)
        if ivalue <= 0:
            raise argparse.ArgumentTypeError(f"'{value}' phải là số nguyên dương (> 0).")
        return ivalue
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' không phải là số nguyên hợp lệ.")


def parse_arguments() -> argparse.Namespace:
    """Parses command-line arguments for the bot."""
    parser = argparse.ArgumentParser(
        description="Facebook Group Automation Bot - Production Runner",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the workflow (filter eligible groups, check cooldowns) without opening Chrome or posting.",
    )
    parser.add_argument(
        "--check-dom",
        action="store_true",
        help="Run DOM Canary inspection on selectors to detect UI drift or broken paths without posting.",
    )
    parser.add_argument(
        "--check-account-status",
        action="store_true",
        help="Mở Chrome ở chế độ chỉ đọc để kiểm tra Account Status và Support Inbox của tài khoản Facebook.",
    )
    parser.add_argument(
        "--check-membership",
        action="store_true",
        help="Khởi chạy Chrome thực tế để kiểm tra trạng thái thành viên nhóm (ALREADY_JOINED, PENDING_APPROVAL, NOT_JOINED).",
    )
    parser.add_argument(
        "--join-groups",
        action="store_true",
        help="Chạy quy trình tự động kiểm tra và gia nhập các nhóm Facebook trong danh sách.",
    )
    parser.add_argument(
        "--join-limit",
        type=check_positive_int,
        default=10,
        help="Giới hạn số lượng nhóm tối đa sẽ xử lý trong ca gia nhập (mặc định: 10).",
    )
    parser.add_argument(
        "--default-answer",
        type=str,
        default="Tôi đồng ý tuân thủ nội quy nhóm",
        help="Câu trả lời mẫu cho biểu mẫu câu hỏi gia nhập nhóm.",
    )
    parser.add_argument(
        "--join-delay-min",
        type=float,
        default=15.0,
        help="Thời gian giãn cách tối thiểu (giây) sau khi gửi yêu cầu tham gia nhóm mới.",
    )
    parser.add_argument(
        "--join-delay-max",
        type=float,
        default=35.0,
        help="Thời gian giãn cách tối đa (giây) sau khi gửi yêu cầu tham gia nhóm mới.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display historical posting status and 24h cooldown statistics from history.json.",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="Open Chrome in interactive mode to log in to Facebook and save profile session.",
    )
    parser.add_argument(
        "--logout",
        action="store_true",
        help="Đăng xuất tài khoản Facebook bằng cách xóa sạch session, cookies và cache khỏi Chrome profile.",
    )
    parser.add_argument(
        "--batch-size",
        type=check_positive_int,
        default=None,
        help="Override the maximum number of groups to post in this session (> 0).",
    )
    parser.add_argument(
        "--url",
        type=str,
        default=None,
        help="Post to a single group URL directly (Tracer bullet test mode).",
    )
    parser.add_argument(
        "--image",
        "--images",
        nargs="+",
        dest="images",
        default=None,
        help="Đường dẫn đến một hoặc nhiều file ảnh đính kèm (mặc định tự động quét repo/images/).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=False,
        help="Chạy Chrome ở chế độ ẩn hoàn toàn (không mở cửa sổ trên màn hình).",
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        default=False,
        help="Bắt buộc mở cửa sổ Chrome (ghi đè HEADLESS=true trong .env).",
    )
    parser.add_argument(
        "--headless-mode",
        choices=["new", "offscreen"],
        default=None,
        help="Chế độ ẩn trình duyệt: 'new' (tiết kiệm RAM) hoặc 'offscreen' (Ghost mode an toàn tuyệt đối).",
    )
    parser.add_argument(
        "--account",
        type=str,
        default=None,
        help="ID tài khoản (người dùng) trong accounts.json cần chạy (mặc định: default).",
    )
    parser.add_argument(
        "--accounts",
        type=str,
        default=None,
        help="Danh sách ID tài khoản chạy song song trên các tiến trình độc lập, phân cách bằng dấu phẩy (vd: default,acc_2).",
    )
    parser.add_argument(
        "--all-accounts",
        action="store_true",
        default=False,
        help="Chạy song song tất cả tài khoản đang kích hoạt trong accounts.json trên các tiến trình độc lập.",
    )
    parser.add_argument(
        "--list-accounts",
        action="store_true",
        default=False,
        help="Hiển thị danh sách tài khoản/người dùng trong accounts.json và thoát.",
    )
    return parser.parse_args()


def run_dom_check(config: BotConfig, logger: logging.Logger, stop_event: Optional[Any] = None) -> int:
    """Runs a DOM health canary scan on Facebook selectors."""
    if stop_event and stop_event.is_set():
        logger.warning("🛑 Dừng kiểm tra DOM theo yêu cầu (Stop Requested).")
        return 1
    logger.info("🔍 Bắt đầu kiểm tra sức khỏe DOM Facebook (DOM Canary Check)...")
    local_selectors = config.json_dir / "selectors.json"
    shared_selectors = getattr(config, "selectors_file", local_selectors)
    target_selectors = local_selectors if local_selectors.is_file() else shared_selectors
    selectors_url = getattr(config, "selectors_remote_url", "") or os.environ.get("SELECTORS_REMOTE_URL", "").strip()
    if selectors_url:
        sync_selectors(selectors_url, target_selectors, custom_logger=logger)

    selectors_file = str(target_selectors)

    with get_driver(config) as driver:
        if stop_event and stop_event.is_set():
            logger.warning("🛑 Dừng kiểm tra DOM theo yêu cầu (Stop Requested).")
            return 1
        driver.get("https://www.facebook.com")
        if stop_event and stop_event.is_set():
            logger.warning("🛑 Dừng kiểm tra DOM theo yêu cầu (Stop Requested).")
            return 1
        inspector = DOMInspector(selectors_file=selectors_file)
        report = inspector.inspect_page(driver, check_situational=False)

    print(report.format_table())
    logger.info("--- BÁO CÁO SỨC KHỎE DOM ---")
    logger.info("Tổng component kiểm tra: %d", len(report.components))
    logger.info("Khớp selector chính: %d", len(report.passed))
    logger.info("Phát hiện trôi dạt (Fallback): %d", len(report.warned))
    logger.info("Component hỏng hoàn toàn: %d", len(report.broken))

    if not report.is_healthy:
        broken_names = [c.name for c in report.broken]
        logger.error("🚨 DOM Facebook có thành phần bị hỏng: %s", broken_names)
        return 1

    logger.info("✅ Tất cả các selector đều hoạt động ổn định!")
    return 0


def run_account_status_check(
    config: BotConfig,
    logger: logging.Logger,
    stop_event: Optional[Any] = None,
) -> int:
    """Runs a read-only check on Facebook Account Status and Support Inbox."""
    logger.info("🛡️ Bắt đầu kiểm tra trạng thái tài khoản (Account Status & Support Inbox)...")
    report = inspect_account_status(config, logger, stop_event=stop_event)
    summary = report.format_summary()
    print("\n" + "=" * 60)
    print(summary)
    print("=" * 60 + "\n")
    for line in summary.splitlines():
        if line.strip():
            logger.info(line)
    exit_map = {
        AccountRestrictionState.HEALTHY: 0,
        AccountRestrictionState.RESTRICTED: 2,
        AccountRestrictionState.NEEDS_LOGIN: 3,
    }
    return exit_map.get(report.overall_state, 1)


def show_status(config: BotConfig, logger: logging.Logger) -> int:
    """Displays posting history summary and active cooldown counts."""
    history_file = str(config.json_dir / "history.json")
    state_mgr = StateManager(history_file)
    summary = state_mgr.get_summary(cooldown_hours=config.cooldown_hours)

    print("\n" + "=" * 55)
    print(f"{'📊 LỊCH SỬ ĐĂNG BÀI FACEBOOK':^55}")
    print("=" * 55)
    print(f"Tổng số nhóm từng tương tác : {summary.get('total_groups_tracked', 0)}")
    print(f"Tổng số lượt đăng thành công: {summary.get('total_successful_posts', 0)}")
    print(f"Số nhóm đang bị Cooldown 24h: {summary.get('active_cooldown_count', 0)}")
    print(f"Nhóm vừa đăng gần nhất      : {summary.get('last_posted_group', 'N/A')}")
    print(f"Thời điểm đăng gần nhất     : {summary.get('last_posted_time', 'N/A')}")
    print("=" * 55 + "\n")
    return 0


def run_check_membership(config: BotConfig, logger: logging.Logger, target_url: Optional[str] = None) -> int:
    """Runs a live Chrome inspection to determine group membership status."""
    import time
    from services.group_verifier import GroupMembershipVerifier
    from helpers.common_helpers import load_group_targets

    url = target_url
    if not url:
        groups = load_group_targets(str(config.json_dir / "links.json"))
        if groups and groups[0].get("url"):
            url = groups[0]["url"]
        else:
            logger.error("❌ Không tìm thấy URL nhóm nào trong links.json.")
            return 1

    logger.info("🌐 Khởi chạy Google Chrome để kiểm tra nhóm: %s", url)
    local_selectors = config.json_dir / "selectors.json"
    shared_selectors = getattr(config, "selectors_file", local_selectors)
    selectors_path = str(local_selectors if local_selectors.is_file() else shared_selectors)
    verifier = GroupMembershipVerifier(selectors_path=selectors_path)

    with get_driver(config) as driver:
        driver.get(url)
        time.sleep(3.0)
        status = verifier.check_status(driver)

    print("\n" + "=" * 60)
    print(f"{'🔍 KẾT QUẢ KIỂM TRA THÀNH VIÊN TRÊN CHROME':^60}")
    print("=" * 60)
    print(f"Nhóm kiểm tra : {url}")
    print(f"Trạng thái    : {status.value}")
    if status.value == "ALREADY_JOINED":
        print("Chi tiết      : ✅ Tài khoản đã là thành viên của nhóm này.")
    elif status.value == "PENDING_APPROVAL":
        print("Chi tiết      : ⏳ Yêu cầu gia nhập đang chờ quản trị viên phê duyệt.")
    elif status.value == "NOT_JOINED":
        print("Chi tiết      : 👉 Tài khoản chưa tham gia nhóm này (có nút 'Tham gia').")
    elif status.value == "ACTION_BLOCKED":
        print("Chi tiết      : 🚨 Tài khoản đang bị Facebook tạm khóa tính năng.")
    else:
        print("Chi tiết      : ❓ Chưa nhận diện được trạng thái trên giao diện hiện tại.")
    print("=" * 60 + "\n")
    return 0


def _strip_multi_account_flags(argv: List[str]) -> List[str]:
    """Removes orchestrator-only flags before forwarding CLI arguments to child account subprocesses."""
    forwarded: List[str] = []
    skip_next = False
    for arg in argv:
        if skip_next:
            skip_next = False
            continue
        if arg in ("--account", "--accounts"):
            skip_next = True
            continue
        if arg.startswith("--account=") or arg.startswith("--accounts="):
            continue
        if arg in ("--all-accounts", "--list-accounts"):
            continue
        forwarded.append(arg)
    return forwarded


def list_accounts_cli(acct_mgr: Optional[AccountManager] = None) -> int:
    """Prints configured Facebook user workspaces and their health/port summary."""
    mgr = acct_mgr or AccountManager()
    accounts = mgr.list_accounts()
    print("\n" + "=" * 78)
    print(f"{'👥 DANH SÁCH TÀI KHOẢN (NGƯỜI DÙNG)':^78}")
    print("=" * 78)
    print(f"{'ID':<18} | {'TÊN HIỂN THỊ':<24} | {'PORT':<6} | {'SESSION':<10} | {'TRẠNG THÁI'}")
    print("-" * 78)
    for acc in accounts:
        summary = mgr.get_account_summary(acc.id)
        sess = "Đã lưu" if summary["has_session"] else "Chưa ĐN"
        if summary["is_blocked"]:
            st = f"Bị khóa ({summary['blocked_remaining_hours']}h)"
        elif not acc.enabled:
            st = "Đã tắt"
        elif not summary["has_credentials"]:
            st = "Thiếu Email/MK"
        else:
            st = "Sẵn sàng"
        print(f"{acc.id:<18} | {acc.name[:24]:<24} | {acc.debug_port:<6} | {sess:<10} | {st}")
    print("=" * 78 + "\n")
    return 0


def run_multi_accounts_cli(
    account_ids: List[str],
    raw_argv: Optional[List[str]] = None,
    acct_mgr: Optional[AccountManager] = None,
) -> int:
    """Spawns an independent OS subprocess for each target account and aggregates exit codes."""
    mgr = acct_mgr or AccountManager()
    unique_ids: List[str] = []
    for raw_id in account_ids:
        cid = raw_id.strip()
        if cid and cid not in unique_ids:
            mgr.get_account(cid)  # Fail-fast validation before spawning
            unique_ids.append(cid)

    if not unique_ids:
        print("❌ Không có tài khoản hợp lệ nào để chạy.", file=sys.stderr)
        return 1

    forwarded = _strip_multi_account_flags(raw_argv if raw_argv is not None else sys.argv[1:])
    main_script = str(Path(__file__).resolve())
    processes: List[tuple[str, subprocess.Popen]] = []

    print(f"🚀 Khởi chạy song song {len(unique_ids)} tiến trình tài khoản: {', '.join(unique_ids)}")
    for acc_id in unique_ids:
        cmd = [sys.executable, main_script, "--account", acc_id, *forwarded]
        proc = subprocess.Popen(cmd)
        processes.append((acc_id, proc))
        print(f"  • [{acc_id}] PID={proc.pid} đang chạy độc lập...")

    results: List[tuple[str, int]] = []
    for acc_id, proc in processes:
        rc = proc.wait()
        results.append((acc_id, rc))

    print("\n" + "=" * 60)
    print(f"{'📊 TỔNG KẾT ĐA TIẾN TRÌNH TÀI KHOẢN':^60}")
    print("=" * 60)
    for acc_id, rc in results:
        label = "✅ OK" if rc == 0 else (f"🚨 BLOCKED ({rc})" if rc == 2 else (f"🔑 NEEDS_LOGIN ({rc})" if rc == 3 else f"❌ LỖI ({rc})"))
        print(f"{acc_id:<25} | Exit={rc:<3} | {label}")
    print("=" * 60 + "\n")

    for priority_code in (2, 3, 1):
        if any(rc == priority_code for _, rc in results):
            return priority_code
    return max((rc for _, rc in results), default=0)


def main() -> int:
    """Main CLI execution flow."""
    args = parse_arguments()

    if getattr(args, "list_accounts", False) is True:
        return list_accounts_cli()

    raw_accounts = getattr(args, "accounts", None)
    all_accounts_flag = getattr(args, "all_accounts", False) is True
    if all_accounts_flag or (isinstance(raw_accounts, str) and bool(raw_accounts.strip())):
        try:
            mgr = AccountManager()
            if all_accounts_flag:
                target_ids = [a.id for a in mgr.list_accounts() if a.enabled]
            else:
                target_ids = [s.strip() for s in str(raw_accounts).split(",") if s.strip()]
            return run_multi_accounts_cli(target_ids, sys.argv[1:], acct_mgr=mgr)
        except Exception as err:
            print(f"❌ Lỗi chạy đa tài khoản: {err}", file=sys.stderr)
            return 1

    raw_account = getattr(args, "account", None)
    account_id = raw_account.strip() if isinstance(raw_account, str) and raw_account.strip() else None

    try:
        if account_id is not None:
            config = AccountManager().resolve_bot_config(account_id)
        else:
            config = BotConfig.from_env()
    except Exception as err:
        print(f"❌ Lỗi nạp cấu hình .env: {err}", file=sys.stderr)
        return 1

    # Apply CLI headless overrides
    replace_kwargs = {}
    if getattr(args, "no_headless", False) is True:
        replace_kwargs["headless"] = False
    elif getattr(args, "headless", False) is True:
        replace_kwargs["headless"] = True

    if getattr(args, "headless_mode", None) in ("new", "offscreen"):
        replace_kwargs["headless_mode"] = args.headless_mode

    if replace_kwargs:
        if dataclasses.is_dataclass(config):
            config = dataclasses.replace(config, **replace_kwargs)
        else:
            for k, v in replace_kwargs.items():
                setattr(config, k, v)

    if account_id is not None:
        logger = get_account_logger(account_id, config.logs_dir / "bot.log")
    else:
        logger = setup_logger("FacebookBot", str(config.logs_dir / "bot.log"))
    logger.info(
        "Cấu hình phiên chạy CLI [%s]: Headless=%s (mode=%s, port=%s)",
        getattr(config, "account_id", "default"),
        config.headless,
        config.headless_mode,
        config.debug_port,
    )

    if args.status:
        return show_status(config, logger)

    if args.check_dom:
        return run_dom_check(config, logger)

    if getattr(args, "check_account_status", False) is True:
        return run_account_status_check(config, logger)

    if getattr(args, "check_membership", False) is True:
        return run_check_membership(config, logger, target_url=args.url)

    lock_path = getattr(config, "lock_file", config.data_dir / "bot.lock")

    if getattr(args, "join_groups", False) is True:
        lock = ProcessLock(lock_path)
        if not lock.acquire():
            logger.critical("❌ Tài khoản này đang có một tiến trình bot khác chạy. Không thể chạy đồng thời.")
            return 1
        try:
            targets = [args.url] if args.url else None
            bot = FacebookBot(config=config, target_links=targets, custom_logger=logger)
            results = bot.join_groups(
                dry_run=args.dry_run,
                join_limit=args.join_limit,
                default_answer=args.default_answer,
                delay_min=args.join_delay_min,
                delay_max=args.join_delay_max,
            )
            if any(r.get("status") == "NEEDS_LOGIN" for r in results):
                return 3
            if any(r.get("status") == "ACTION_BLOCKED" for r in results):
                return 2
            if results and all(r.get("status") in ("FAILED", "UNKNOWN") for r in results):
                return 1
            return 0
        except Exception as err:
            logger.critical("❌ Lỗi nghiêm trọng khi thực hiện gia nhập nhóm: %s", err, exc_info=True)
            return 1
        finally:
            lock.release()

    if args.login:
        bot = FacebookBot(config=config, custom_logger=logger)
        ok = bot.login_interactive()
        return 0 if ok else 1

    if getattr(args, "logout", False) is True:
        bot = FacebookBot(config=config, custom_logger=logger)
        bot.logout()
        print("✅ Đã đăng xuất Facebook thành công (Session Chrome đã được dọn sạch).")
        return 0

    lock = ProcessLock(lock_path)
    if not lock.acquire():
        logger.critical("❌ Tài khoản này đang có một tiến trình bot khác chạy. Không thể chạy đồng thời.")
        return 1

    try:
        targets = [args.url] if args.url else None
        bot = FacebookBot(
            config=config,
            target_links=targets,
            images=args.images,
            custom_logger=logger,
        )
        results = bot.run(dry_run=args.dry_run, custom_batch_size=args.batch_size)

        if any(r.get("status") == "NEEDS_LOGIN" for r in results):
            return 3
        if any(r.get("status") == "ACTION_BLOCKED" for r in results) or bot.circuit_breaker.is_tripped():
            return 2
        if results and all(r.get("status") in ("FAILED", "UNKNOWN") for r in results):
            return 1
        return 0
    except Exception as err:
        logger.critical("❌ Lỗi nghiêm trọng trong quá trình vận hành bot: %s", err, exc_info=True)
        return 1
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
