"""
Configuration Management for Facebook Automation Bot.

Provides an immutable, validated, single source of truth for bot parameters,
timing delays, anti-ban thresholds, and filesystem paths.
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Dict, Optional
from dotenv import dotenv_values


def get_user_data_dir(app_name: str = "FacebookAutomationBot", base_dir: Optional[Path] = None) -> Path:
    """
    Resolves persistent user data directory (Zero Data Loss across app updates).

    Priority:
    1. FACEBOOK_BOT_DATA_DIR environment variable (explicit override/testing)
    2. Frozen package mode (PyInstaller sys.frozen == True):
       - Windows: %LOCALAPPDATA%\\<app_name>
       - macOS: ~/Library/Application Support/<app_name>
       - Linux: ~/.local/share/<app_name> (or $XDG_DATA_HOME/<app_name>)
    3. Developer mode: base_dir or repo directory
    """
    env_override = os.environ.get("FACEBOOK_BOT_DATA_DIR")
    if env_override and env_override.strip():
        target = Path(env_override.strip()).resolve()
        target.mkdir(parents=True, exist_ok=True)
        return target

    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        target = base / app_name
        target.mkdir(parents=True, exist_ok=True)
        return target

    return base_dir.resolve() if base_dir else Path(__file__).resolve().parent


def get_default_env_path(base_dir: Optional[Path] = None) -> Path:
    """Returns the default path to .env file based on environment (frozen vs dev)."""
    resolved_base = base_dir.resolve() if base_dir else Path(__file__).resolve().parent
    data_dir = get_user_data_dir(base_dir=resolved_base)
    if (data_dir / ".env").exists():
        return data_dir / ".env"
    return resolved_base / ".env"


def _seed_template_files(src_base: Path, dst_data: Path) -> None:
    """
    Copies default JSON templates and starter .env to user data directory
    if they do not already exist, preventing missing file errors on fresh installs.
    """
    dst_json = dst_data / "json"
    dst_json.mkdir(parents=True, exist_ok=True)
    src_json = src_base / "json"

    if src_json.is_dir():
        for filename in ("selectors.json", "links.json", "posts.json", "history.json", "groups_meta.json"):
            dst_file = dst_json / filename
            src_file = src_json / filename
            if not dst_file.exists() and src_file.exists():
                try:
                    shutil.copy2(src_file, dst_file)
                except Exception:
                    pass

    # Ensure links.json exists with valid empty schema contract if missing
    dst_links = dst_json / "links.json"
    if not dst_links.exists():
        try:
            dst_links.write_text('{\n    "groups": [],\n    "target_links": []\n}\n', encoding="utf-8")
        except Exception:
            pass

    dst_env = dst_data / ".env"
    if not dst_env.exists():
        src_env = src_base / ".env"
        src_env_ex = src_base / ".env.example"
        if src_env.exists():
            try:
                shutil.copy2(src_env, dst_env)
            except Exception:
                pass
        elif src_env_ex.exists():
            try:
                shutil.copy2(src_env_ex, dst_env)
            except Exception:
                pass


class ConfigurationError(ValueError):
    """Raised when configuration is missing, invalid, or malformed."""
    pass


APP_VERSION = "2.0.1"
DEFAULT_UPDATE_CHECK_URL = (
    "https://raw.githubusercontent.com/teomoney1999/facebook_automation/main/version.json"
)
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def read_env_values(env_path: Path | str) -> Dict[str, str]:
    """Read key-value pairs from a .env file without mutating os.environ."""
    path = Path(env_path)
    if not path.is_file():
        return {}
    raw = dotenv_values(dotenv_path=path)
    return {k: str(v) for k, v in raw.items() if k and v is not None}


@dataclass(frozen=True)
class BotConfig:
    """Immutable configuration container for FacebookBot."""

    # Account Identity & Application Version
    account_id: str = "default"
    app_version: str = APP_VERSION
    update_url: Optional[str] = DEFAULT_UPDATE_CHECK_URL
    selectors_remote_url: str = ""

    # Credentials (validated fail-fast)
    email: str = ""
    password: str = ""

    # Timing & Anti-ban Parameters
    min_delay_between_posts: float = 45.0
    max_delay_between_posts: float = 90.0
    max_posts_per_run: int = 10
    timeout: int = 15
    debug_port: int = 9224
    cooldown_hours: int = 24
    strip_newlines: bool = False

    # Group Joining Timing & Batch Parameters
    join_delay_min: float = 15.0
    join_delay_max: float = 35.0
    join_limit: int = 10

    # Headless / Silent Browser Execution
    headless: bool = False
    headless_mode: str = "new"

    # Absolute Filesystem Paths
    base_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent)
    data_dir: Optional[Path] = None
    account_dir: Optional[Path] = None
    logs_dir: Path = field(init=False)
    screenshots_dir: Path = field(init=False)
    json_dir: Path = field(init=False)
    profile_dir: Path = field(init=False)
    images_dir: Path = field(init=False)
    lock_file: Path = field(init=False)
    selectors_file: Path = field(init=False)

    def __post_init__(self):
        # Validate account identifier before resolving any directory path
        if not self.account_id or not _ACCOUNT_ID_RE.match(self.account_id):
            raise ConfigurationError(
                f"Invalid account_id '{self.account_id}'. Must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,63}}$."
            )

        # Fail fast on credentials
        if not self.email or not self.email.strip():
            raise ConfigurationError("EMAIL is missing or empty. Please set it in .env")
        if not self.password or not self.password.strip():
            raise ConfigurationError("PASSWORD is missing or empty. Please set it in .env")

        # Validate anti-ban & timing constraints
        if self.min_delay_between_posts < 0:
            raise ConfigurationError("MIN_DELAY_BETWEEN_POSTS must be non-negative.")
        if self.max_delay_between_posts < self.min_delay_between_posts:
            raise ConfigurationError(
                f"MAX_DELAY_BETWEEN_POSTS ({self.max_delay_between_posts}s) "
                f"cannot be smaller than MIN_DELAY_BETWEEN_POSTS ({self.min_delay_between_posts}s)."
            )
        if self.max_posts_per_run <= 0:
            raise ConfigurationError("MAX_POSTS_PER_RUN must be greater than 0.")
        if self.timeout <= 0:
            raise ConfigurationError("TIMEOUT must be greater than 0.")
        if self.cooldown_hours <= 0:
            raise ConfigurationError("COOLDOWN_HOURS must be greater than 0.")
        if self.join_delay_min < 0:
            raise ConfigurationError("JOIN_DELAY_MIN must be non-negative.")
        if self.join_delay_max < self.join_delay_min:
            raise ConfigurationError(
                f"JOIN_DELAY_MAX ({self.join_delay_max}s) cannot be smaller than JOIN_DELAY_MIN ({self.join_delay_min}s)."
            )
        if self.join_limit <= 0:
            raise ConfigurationError("JOIN_LIMIT must be greater than 0.")
        if not (1024 <= self.debug_port <= 65535):
            raise ConfigurationError(f"DEBUG_PORT must be between 1024 and 65535, got {self.debug_port}.")

        # Validate headless mode
        if self.headless_mode not in ("new", "offscreen"):
            raise ConfigurationError(
                f"HEADLESS_MODE must be either 'new' or 'offscreen', got '{self.headless_mode}'."
            )

        # Compute derived paths (object.__setattr__ used for frozen dataclass)
        resolved_base = self.base_dir.resolve()
        resolved_data = (
            self.data_dir.resolve()
            if self.data_dir is not None
            else get_user_data_dir(base_dir=resolved_base)
        )
        if self.account_dir is not None:
            resolved_account = self.account_dir.resolve()
        elif self.account_id == "default":
            resolved_account = resolved_data
        else:
            resolved_account = (resolved_data / "accounts" / self.account_id).resolve()

        resolved_logs = resolved_account / "logs"
        resolved_screenshots = resolved_logs / "screenshots"
        resolved_json = resolved_account / "json"
        resolved_profile = resolved_account / "FacebookBotProfile"
        resolved_images = resolved_account / "images"
        resolved_lock = resolved_account / "bot.lock"
        resolved_selectors = resolved_data / "json" / "selectors.json"

        object.__setattr__(self, "base_dir", resolved_base)
        object.__setattr__(self, "data_dir", resolved_data)
        object.__setattr__(self, "account_dir", resolved_account)
        object.__setattr__(self, "logs_dir", resolved_logs)
        object.__setattr__(self, "screenshots_dir", resolved_screenshots)
        object.__setattr__(self, "json_dir", resolved_json)
        object.__setattr__(self, "profile_dir", resolved_profile)
        object.__setattr__(self, "images_dir", resolved_images)
        object.__setattr__(self, "lock_file", resolved_lock)
        object.__setattr__(self, "selectors_file", resolved_selectors)

        # Ensure runtime directories exist
        resolved_data.mkdir(parents=True, exist_ok=True)
        (resolved_data / "json").mkdir(parents=True, exist_ok=True)
        resolved_account.mkdir(parents=True, exist_ok=True)
        resolved_logs.mkdir(parents=True, exist_ok=True)
        resolved_screenshots.mkdir(parents=True, exist_ok=True)
        resolved_json.mkdir(parents=True, exist_ok=True)

        # Auto-seed template files if data_dir is separate from base_dir
        if resolved_data != resolved_base:
            _seed_template_files(resolved_base, resolved_data)

        # Ensure per-account workspace has links.json when isolated from data_dir
        if resolved_account != resolved_data:
            acc_links = resolved_json / "links.json"
            if not acc_links.exists():
                try:
                    acc_links.write_text('{\n    "groups": [],\n    "target_links": []\n}\n', encoding="utf-8")
                except Exception:
                    pass

    def __repr__(self) -> str:
        # Prevent credential leak in logs/terminal
        return (
            f"BotConfig(account_id='{self.account_id}', email='{self.email}', password='***', "
            f"delays=({self.min_delay_between_posts}s, {self.max_delay_between_posts}s), "
            f"max_posts_per_run={self.max_posts_per_run}, timeout={self.timeout}s, "
            f"debug_port={self.debug_port}, cooldown_hours={self.cooldown_hours}h, "
            f"headless={self.headless} ({self.headless_mode}), "
            f"base_dir='{self.base_dir}', data_dir='{self.data_dir}', account_dir='{self.account_dir}')"
        )

    @classmethod
    def from_env(
        cls,
        env_path: Optional[str] = None,
        validate_credentials: bool = True,
        data_dir: Optional[Path] = None,
        account_id: str = "default",
        account_dir: Optional[Path] = None,
    ) -> "BotConfig":
        """Load and validate configuration from .env or environment variables without mutating os.environ."""
        repo_dir = Path(__file__).resolve().parent
        inferred_base = (
            Path(env_path).resolve().parent
            if (env_path and account_id == "default" and account_dir is None and Path(env_path).resolve().parent != repo_dir)
            else repo_dir
        )
        resolved_data_dir = (
            Path(data_dir).resolve()
            if data_dir
            else get_user_data_dir(base_dir=inferred_base)
        )
        if account_dir is not None:
            resolved_account_dir = Path(account_dir).resolve()
        elif account_id == "default":
            resolved_account_dir = resolved_data_dir
        else:
            resolved_account_dir = (resolved_data_dir / "accounts" / account_id).resolve()

        if env_path:
            env_file = Path(env_path).resolve()
        elif (resolved_account_dir / ".env").exists():
            env_file = resolved_account_dir / ".env"
        elif account_id == "default" and (resolved_data_dir / ".env").exists():
            env_file = resolved_data_dir / ".env"
        elif account_id == "default":
            env_file = repo_dir / ".env"
        else:
            env_file = resolved_account_dir / ".env"

        file_env = read_env_values(env_file)
        isolated_keys = {"EMAIL", "PASSWORD", "DEBUG_PORT"}

        def _get_raw(key: str) -> Optional[str]:
            # Explicit env_path or non-default account isolates credentials & debug port from os.environ
            if env_path is not None or account_id != "default":
                if key in file_env:
                    return file_env[key]
                if account_id != "default" and key in isolated_keys:
                    return None
                return os.getenv(key)
            val = os.getenv(key)
            if val is not None:
                return val
            return file_env.get(key)

        email = (_get_raw("EMAIL") or "").strip()
        password = (_get_raw("PASSWORD") or "").strip()

        if not validate_credentials:
            email = email or "dry_run@example.com"
            password = password or "dummy_password"

        def _get_float(key: str, default: float) -> float:
            val = _get_raw(key)
            if val is not None and val.strip() != "":
                try:
                    return float(val.strip())
                except ValueError:
                    raise ConfigurationError(
                        f"Environment variable '{key}' must be a valid float, got '{val}'."
                    )
            return default

        def _get_int(key: str, default: int) -> int:
            val = _get_raw(key)
            if val is not None and val.strip() != "":
                try:
                    return int(val.strip())
                except ValueError:
                    raise ConfigurationError(
                        f"Environment variable '{key}' must be a valid integer, got '{val}'."
                    )
            return default

        return cls(
            account_id=account_id,
            email=email,
            password=password,
            min_delay_between_posts=_get_float("MIN_DELAY_BETWEEN_POSTS", 45.0),
            max_delay_between_posts=_get_float("MAX_DELAY_BETWEEN_POSTS", 90.0),
            max_posts_per_run=_get_int("MAX_POSTS_PER_RUN", 10),
            timeout=_get_int("TIMEOUT", 15),
            debug_port=_get_int("DEBUG_PORT", 9224),
            cooldown_hours=_get_int("COOLDOWN_HOURS", 24),
            join_delay_min=_get_float("JOIN_DELAY_MIN", 15.0),
            join_delay_max=_get_float("JOIN_DELAY_MAX", 35.0),
            join_limit=_get_int("JOIN_LIMIT", 10),
            strip_newlines=(_get_raw("STRIP_NEWLINES") or "false").strip().lower() in ("true", "1", "yes"),
            headless=(_get_raw("HEADLESS") or "false").strip().lower() in ("true", "1", "yes"),
            headless_mode=(_get_raw("HEADLESS_MODE") or "new").strip().lower() or "new",
            update_url=(_get_raw("UPDATE_CHECK_URL") or "").strip() or DEFAULT_UPDATE_CHECK_URL,
            selectors_remote_url=(_get_raw("SELECTORS_REMOTE_URL") or "").strip(),
            base_dir=inferred_base,
            data_dir=resolved_data_dir,
            account_dir=resolved_account_dir,
        )


_global_config: Optional[BotConfig] = None


def get_config(
    reload: bool = False,
    env_path: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> BotConfig:
    """Retrieve or initialize global immutable BotConfig instance."""
    global _global_config
    if _global_config is None or reload:
        _global_config = BotConfig.from_env(env_path=env_path, data_dir=data_dir)
    return _global_config
