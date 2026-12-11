"""
Multi-Account (User Workspace) Registry & Lifecycle Manager.

Models each Facebook account as an isolated user workspace with its own Chrome profile,
debugging port, credentials/config (.env), target groups (links.json), post drafts (posts.json),
posting history/cooldowns (history.json), logs, and process lock, while keeping the
primary 'default' account 100% backward-compatible at the root data directory.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any, Dict, List, Optional
import unicodedata

try:
    from config import BotConfig, ConfigurationError, get_user_data_dir, read_env_values
    from helpers.common_helpers import ensure_group_targets_file, load_group_targets
    from services.posting_plan import PostItem, load_posts_collection, save_posts_collection
    from services.state_manager import StateManager
except ImportError:
    from repo.config import BotConfig, ConfigurationError, get_user_data_dir, read_env_values
    from repo.helpers.common_helpers import ensure_group_targets_file, load_group_targets
    from repo.services.posting_plan import PostItem, load_posts_collection, save_posts_collection
    from repo.services.state_manager import StateManager

DEFAULT_ACCOUNT_ID = "default"
DEFAULT_ACCOUNT_NAME = "Tài khoản chính"
DEFAULT_DEBUG_PORT = 9224
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def slugify_account_id(name: str, existing_ids: Optional[set[str]] = None) -> str:
    """Generates a filesystem-safe unique account slug from a human display name."""
    existing = existing_ids or set()
    normalized = unicodedata.normalize("NFKD", (name or "").strip())
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9_-]+", "_", ascii_text).strip("_-")
    if not slug or slug == DEFAULT_ACCOUNT_ID:
        slug = "user"
    slug = slug[:48]
    if slug not in existing:
        return slug
    idx = 2
    while f"{slug}_{idx}" in existing:
        idx += 1
    return f"{slug}_{idx}"


@dataclass(frozen=True)
class AccountProfile:
    """Represents one isolated Facebook user workspace."""

    id: str
    name: str
    data_dir: Path
    enabled: bool = True
    debug_port: int = DEFAULT_DEBUG_PORT
    is_legacy: bool = False
    created_at: str = ""

    @property
    def account_dir(self) -> Path:
        if self.is_legacy or self.id == DEFAULT_ACCOUNT_ID:
            return self.data_dir.resolve()
        return (self.data_dir / "accounts" / self.id).resolve()

    @property
    def env_file(self) -> Path:
        return self.account_dir / ".env"

    @property
    def profile_dir(self) -> Path:
        return self.account_dir / "FacebookBotProfile"

    @property
    def json_dir(self) -> Path:
        return self.account_dir / "json"

    @property
    def links_file(self) -> Path:
        return self.json_dir / "links.json"

    @property
    def posts_file(self) -> Path:
        return self.json_dir / "posts.json"

    @property
    def history_file(self) -> Path:
        return self.json_dir / "history.json"

    @property
    def logs_dir(self) -> Path:
        return self.account_dir / "logs"

    @property
    def screenshots_dir(self) -> Path:
        return self.logs_dir / "screenshots"

    @property
    def images_dir(self) -> Path:
        return self.account_dir / "images"

    @property
    def lock_file(self) -> Path:
        return self.account_dir / "bot.lock"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "debug_port": self.debug_port,
            "is_legacy": self.is_legacy,
            "created_at": self.created_at,
        }


class AccountManager:
    """Thread-safe CRUD and runtime config resolver for multi-account user workspaces."""

    def __init__(self, data_dir: Optional[Path] = None, base_dir: Optional[Path] = None):
        self.base_dir = base_dir.resolve() if base_dir else Path(__file__).resolve().parent.parent
        self.data_dir = (
            Path(data_dir).resolve()
            if data_dir is not None
            else get_user_data_dir(base_dir=self.base_dir)
        )
        self.registry_path = self.data_dir / "accounts.json"
        self._lock = threading.RLock()

    def _build_default_account(self) -> AccountProfile:
        env_vals = read_env_values(self.data_dir / ".env")
        raw_port = env_vals.get("DEBUG_PORT", "").strip()
        try:
            port = int(raw_port) if raw_port else DEFAULT_DEBUG_PORT
            if not (1024 <= port <= 65535):
                port = DEFAULT_DEBUG_PORT
        except ValueError:
            port = DEFAULT_DEBUG_PORT
        return AccountProfile(
            id=DEFAULT_ACCOUNT_ID,
            name=DEFAULT_ACCOUNT_NAME,
            data_dir=self.data_dir,
            enabled=True,
            debug_port=port,
            is_legacy=True,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _load_registry(self) -> tuple[str, List[AccountProfile]]:
        with self._lock:
            if not self.registry_path.is_file():
                default_acc = self._build_default_account()
                return DEFAULT_ACCOUNT_ID, [default_acc]

            try:
                raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                default_acc = self._build_default_account()
                return DEFAULT_ACCOUNT_ID, [default_acc]

            accounts: List[AccountProfile] = []
            seen_ids = set()
            for item in raw.get("accounts", []) if isinstance(raw, dict) else []:
                if not isinstance(item, dict):
                    continue
                acc_id = str(item.get("id", "")).strip()
                if not acc_id or not _ACCOUNT_ID_RE.match(acc_id) or acc_id in seen_ids:
                    continue
                seen_ids.add(acc_id)
                try:
                    port = int(item.get("debug_port", DEFAULT_DEBUG_PORT))
                except (TypeError, ValueError):
                    port = DEFAULT_DEBUG_PORT
                accounts.append(
                    AccountProfile(
                        id=acc_id,
                        name=str(item.get("name") or acc_id),
                        data_dir=self.data_dir,
                        enabled=bool(item.get("enabled", True)),
                        debug_port=port,
                        is_legacy=bool(item.get("is_legacy", acc_id == DEFAULT_ACCOUNT_ID)),
                        created_at=str(item.get("created_at", "")),
                    )
                )

            if DEFAULT_ACCOUNT_ID not in seen_ids:
                accounts.insert(0, self._build_default_account())

            active_id = str(raw.get("active_account_id", DEFAULT_ACCOUNT_ID)) if isinstance(raw, dict) else DEFAULT_ACCOUNT_ID
            if active_id not in {a.id for a in accounts}:
                active_id = DEFAULT_ACCOUNT_ID
            return active_id, accounts

    def _save_registry(self, active_account_id: str, accounts: List[AccountProfile]) -> None:
        with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": "1.0",
                "active_account_id": active_account_id,
                "accounts": [a.to_dict() for a in accounts],
            }
            tmp_path: Optional[Path] = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", dir=self.data_dir, delete=False, encoding="utf-8"
                ) as tf:
                    tmp_path = Path(tf.name)
                    json.dump(payload, tf, indent=4, ensure_ascii=False)
                    tf.flush()
                    os.fsync(tf.fileno())
                os.replace(tmp_path, self.registry_path)
                tmp_path = None
            finally:
                if tmp_path and tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)

    def ensure_registry(self) -> List[AccountProfile]:
        """Persists accounts.json if not yet created and returns account list."""
        with self._lock:
            active_id, accounts = self._load_registry()
            if not self.registry_path.is_file():
                self._save_registry(active_id, accounts)
            return accounts

    def list_accounts(self) -> List[AccountProfile]:
        _, accounts = self._load_registry()
        return accounts

    def get_account(self, account_id: str) -> AccountProfile:
        clean_id = (account_id or DEFAULT_ACCOUNT_ID).strip()
        for acc in self.list_accounts():
            if acc.id == clean_id:
                return acc
        raise ConfigurationError(f"Không tìm thấy tài khoản '{clean_id}' trong accounts.json.")

    def get_active_account_id(self) -> str:
        active_id, _ = self._load_registry()
        return active_id

    def set_active_account(self, account_id: str) -> AccountProfile:
        with self._lock:
            _, accounts = self._load_registry()
            target = next((a for a in accounts if a.id == account_id), None)
            if target is None:
                raise ConfigurationError(f"Không tìm thấy tài khoản '{account_id}'.")
            self._save_registry(target.id, accounts)
            return target

    def allocate_debug_port(
        self,
        preferred: Optional[int] = None,
        exclude_account_id: Optional[str] = None,
    ) -> int:
        """Returns a unique Chrome debugging port not occupied by any registered account."""
        _, accounts = self._load_registry()
        used_ports = {
            a.debug_port for a in accounts if a.id != exclude_account_id
        }
        if preferred is not None:
            if not (1024 <= preferred <= 65535):
                raise ConfigurationError(f"DEBUG_PORT phải nằm trong khoảng 1024–65535, nhận được {preferred}.")
            if preferred in used_ports:
                raise ConfigurationError(f"Cổng gỡ lỗi Chrome {preferred} đã được gán cho tài khoản khác.")
            return preferred

        candidate = DEFAULT_DEBUG_PORT + 1
        while candidate in used_ports and candidate <= 65535:
            candidate += 1
        if candidate > 65535:
            raise ConfigurationError("Không còn cổng debug_port khả dụng trong khoảng 1024–65535.")
        return candidate

    def create_account(
        self,
        name: str,
        email: str = "",
        password: str = "",
        debug_port: Optional[int] = None,
        account_id: Optional[str] = None,
        copy_from_account_id: Optional[str] = None,
    ) -> AccountProfile:
        """Creates an isolated user workspace with its own profile, config, groups, posts, and history."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ConfigurationError("Tên hiển thị tài khoản không được để trống.")

        with self._lock:
            active_id, accounts = self._load_registry()
            existing_ids = {a.id for a in accounts}

            if account_id is not None:
                clean_id = account_id.strip()
                if not _ACCOUNT_ID_RE.match(clean_id) or clean_id == DEFAULT_ACCOUNT_ID:
                    raise ConfigurationError(
                        f"ID tài khoản '{clean_id}' không hợp lệ (chỉ dùng chữ/số/'_'/'-', khác 'default')."
                    )
                if clean_id in existing_ids:
                    raise ConfigurationError(f"Tài khoản '{clean_id}' đã tồn tại.")
            else:
                clean_id = slugify_account_id(clean_name, existing_ids)

            allocated_port = self.allocate_debug_port(preferred=debug_port)
            new_acc = AccountProfile(
                id=clean_id,
                name=clean_name,
                data_dir=self.data_dir,
                enabled=True,
                debug_port=allocated_port,
                is_legacy=False,
                created_at=datetime.now(timezone.utc).isoformat(),
            )

            self._initialize_workspace(new_acc, email=email, password=password, copy_from_account_id=copy_from_account_id)
            accounts.append(new_acc)
            self._save_registry(active_id, accounts)
            return new_acc

    def _initialize_workspace(
        self,
        acc: AccountProfile,
        email: str = "",
        password: str = "",
        copy_from_account_id: Optional[str] = None,
    ) -> None:
        acc.account_dir.mkdir(parents=True, exist_ok=True)
        acc.json_dir.mkdir(parents=True, exist_ok=True)
        acc.logs_dir.mkdir(parents=True, exist_ok=True)
        acc.screenshots_dir.mkdir(parents=True, exist_ok=True)
        acc.images_dir.mkdir(parents=True, exist_ok=True)
        acc.profile_dir.mkdir(parents=True, exist_ok=True)

        env_lines = [
            f"# User Workspace: {acc.name} ({acc.id})",
            f"EMAIL={email.strip()}",
            f"PASSWORD={password.strip()}",
            f"DEBUG_PORT={acc.debug_port}",
            "MIN_DELAY_BETWEEN_POSTS=45.0",
            "MAX_DELAY_BETWEEN_POSTS=90.0",
            "MAX_POSTS_PER_RUN=10",
            "JOIN_DELAY_MIN=15.0",
            "JOIN_DELAY_MAX=35.0",
            "JOIN_LIMIT=10",
            "COOLDOWN_HOURS=24",
            "HEADLESS=false",
            "HEADLESS_MODE=new",
        ]
        acc.env_file.write_text("\n".join(env_lines) + "\n", encoding="utf-8")

        copied_groups = False
        copied_posts = False
        if copy_from_account_id:
            try:
                src = self.get_account(copy_from_account_id)
                if src.links_file.is_file():
                    shutil.copy2(src.links_file, acc.links_file)
                    copied_groups = True
                if src.posts_file.is_file():
                    shutil.copy2(src.posts_file, acc.posts_file)
                    copied_posts = True
            except Exception:
                pass

        if not copied_groups:
            ensure_group_targets_file(str(acc.links_file))
        if not copied_posts:
            save_posts_collection(
                acc.posts_file,
                [
                    PostItem(
                        id="post_1",
                        name="Bản nháp 01",
                        content="",
                        images=[],
                        is_selected=True,
                        status="draft",
                    )
                ],
            )
        # Always start each user with a fresh isolated posting history & cooldown state
        StateManager(acc.history_file)

    def update_account(
        self,
        account_id: str,
        name: Optional[str] = None,
        enabled: Optional[bool] = None,
        debug_port: Optional[int] = None,
    ) -> AccountProfile:
        with self._lock:
            active_id, accounts = self._load_registry()
            idx = next((i for i, a in enumerate(accounts) if a.id == account_id), None)
            if idx is None:
                raise ConfigurationError(f"Không tìm thấy tài khoản '{account_id}'.")
            curr = accounts[idx]
            new_name = name.strip() if (name is not None and name.strip()) else curr.name
            new_enabled = curr.enabled if enabled is None else bool(enabled)
            new_port = curr.debug_port
            if debug_port is not None:
                new_port = self.allocate_debug_port(preferred=debug_port, exclude_account_id=curr.id)

            updated = AccountProfile(
                id=curr.id,
                name=new_name,
                data_dir=curr.data_dir,
                enabled=new_enabled,
                debug_port=new_port,
                is_legacy=curr.is_legacy,
                created_at=curr.created_at,
            )
            accounts[idx] = updated
            self._save_registry(active_id, accounts)
            return updated

    def delete_account(self, account_id: str, purge_files: bool = True) -> None:
        with self._lock:
            active_id, accounts = self._load_registry()
            target = next((a for a in accounts if a.id == account_id), None)
            if target is None:
                raise ConfigurationError(f"Không tìm thấy tài khoản '{account_id}'.")
            if target.is_legacy or target.id == DEFAULT_ACCOUNT_ID:
                raise ConfigurationError("Không thể xóa tài khoản mặc định ('default').")

            remaining = [a for a in accounts if a.id != account_id]
            new_active = DEFAULT_ACCOUNT_ID if active_id == account_id else active_id
            self._save_registry(new_active, remaining)

            if purge_files and target.account_dir.exists() and target.account_dir != self.data_dir:
                shutil.rmtree(target.account_dir, ignore_errors=True)

    def resolve_bot_config(
        self,
        account_id: str = DEFAULT_ACCOUNT_ID,
        validate_credentials: bool = True,
        headless: Optional[bool] = None,
        headless_mode: Optional[str] = None,
    ) -> BotConfig:
        """Builds an immutable BotConfig isolated to the given account workspace."""
        acc = self.get_account(account_id)
        env_vals = read_env_values(acc.env_file)
        cfg = BotConfig.from_env(
            env_path=str(acc.env_file),
            validate_credentials=validate_credentials,
            data_dir=self.data_dir,
            account_id=acc.id,
            account_dir=acc.account_dir,
        )
        # If DEBUG_PORT is omitted from account .env, enforce the registry's unique port
        if "DEBUG_PORT" not in env_vals and cfg.debug_port != acc.debug_port:
            from dataclasses import replace
            cfg = replace(cfg, debug_port=acc.debug_port)

        if headless is not None or headless_mode is not None:
            from dataclasses import replace
            overrides: Dict[str, Any] = {}
            if headless is not None:
                overrides["headless"] = headless
            if headless_mode in ("new", "offscreen"):
                overrides["headless_mode"] = headless_mode
            if overrides:
                cfg = replace(cfg, **overrides)
        return cfg

    @staticmethod
    def has_saved_session(acc: AccountProfile) -> bool:
        """Heuristic check for persisted Chrome Facebook session files without opening Chrome."""
        default_prof = acc.profile_dir / "Default"
        if not default_prof.is_dir():
            return False
        candidates = [
            default_prof / "Cookies",
            default_prof / "Network" / "Cookies",
        ]
        return any(p.is_file() and p.stat().st_size > 0 for p in candidates)

    def get_account_summary(self, account_id: str) -> Dict[str, Any]:
        """Returns lightweight non-blocking summary metrics for a user workspace."""
        acc = self.get_account(account_id)
        env_vals = read_env_values(acc.env_file)
        has_creds = bool(env_vals.get("EMAIL", "").strip() and env_vals.get("PASSWORD", "").strip())
        groups = load_group_targets(str(acc.links_file)) if acc.links_file.is_file() else []
        posts = load_posts_collection(acc.posts_file) if acc.posts_file.is_file() else []
        selected_posts = sum(1 for p in posts if p.is_selected and (p.content.strip() or p.images))
        state_mgr = StateManager(acc.history_file)
        is_blocked, rem_secs = state_mgr.is_account_blocked()
        summary = state_mgr.get_summary()

        return {
            "account_id": acc.id,
            "name": acc.name,
            "enabled": acc.enabled,
            "debug_port": acc.debug_port,
            "is_legacy": acc.is_legacy,
            "email": env_vals.get("EMAIL", "").strip(),
            "has_credentials": has_creds,
            "has_session": self.has_saved_session(acc),
            "groups_count": len(groups),
            "posts_count": len(posts),
            "selected_posts_count": selected_posts,
            "is_blocked": is_blocked,
            "blocked_remaining_hours": round(rem_secs / 3600.0, 1) if is_blocked else 0.0,
            "active_cooldown_count": summary.get("active_cooldown_count", 0),
            "total_successful_posts": summary.get("total_successful_posts", 0),
        }
