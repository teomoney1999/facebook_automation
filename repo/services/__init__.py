"""
Services Module for Facebook Automation Bot.

Exports:
- State & History: StateManager, PostRecord, normalize_url
- Post Verification: PostStatus, PostVerificationResult, PostVerifier
- Circuit Breaker: CircuitBreakerState, CircuitBreakerTriggeredError, CircuitBreaker
"""

from .account_manager import (
    AccountManager,
    AccountProfile,
    DEFAULT_ACCOUNT_ID,
)
from .circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerState,
    CircuitBreakerTriggeredError,
)
from .group_verifier import (
    GroupMembershipVerifier,
    MembershipStatus,
)
from .group_joiner import (
    GroupJoiner,
    JoinResult,
)
from .job_dispatcher import (
    JobDispatcher,
    JobItem,
    JobStatus,
)
from .post_verifier import (
    PostStatus,
    PostVerificationResult,
    PostVerifier,
)
from .selector_sync import sync_selectors
from .state_manager import (
    PostRecord,
    StateManager,
    normalize_url,
)
from .updater import (
    UpdateInfo,
    check_for_updates,
    download_update,
    is_newer_version,
    launch_silent_installer,
    parse_version,
)

__all__ = [
    "AccountManager",
    "AccountProfile",
    "DEFAULT_ACCOUNT_ID",
    "StateManager",
    "PostRecord",
    "normalize_url",
    "PostStatus",
    "PostVerificationResult",
    "PostVerifier",
    "CircuitBreakerState",
    "CircuitBreakerTriggeredError",
    "CircuitBreaker",
    "MembershipStatus",
    "GroupMembershipVerifier",
    "GroupJoiner",
    "JoinResult",
    "JobDispatcher",
    "JobItem",
    "JobStatus",
    "sync_selectors",
    "UpdateInfo",
    "check_for_updates",
    "download_update",
    "launch_silent_installer",
    "is_newer_version",
    "parse_version",
]
