"""Read-only Facebook Account Status and Support Inbox inspection service."""

import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By

from browser.driver_manager import get_driver
from helpers.logger import capture_screenshot


class AccountRestrictionState(str, Enum):
    """Explicit account standing states extracted from Facebook status pages."""

    HEALTHY = "HEALTHY"
    RESTRICTED = "RESTRICTED"
    NEEDS_LOGIN = "NEEDS_LOGIN"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


ACCOUNT_STATUS_TARGETS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    (
        "Account Status",
        "account_status",
        (
            "https://www.facebook.com/account_status/",
            "https://accountscenter.facebook.com/account_status/",
        ),
    ),
    (
        "Support Inbox",
        "support_inbox",
        ("https://www.facebook.com/support/",),
    ),
)

_LOGIN_URL_MARKERS: Tuple[str, ...] = ("/login", "/checkpoint", "login.php", "/recover")

_LOGIN_TEXT_MARKERS: Tuple[str, ...] = (
    "log in to facebook",
    "log into facebook",
    "đăng nhập vào facebook",
    "bạn phải đăng nhập để tiếp tục",
    "you must log in to continue",
)

_UNAVAILABLE_MARKERS: Tuple[str, ...] = (
    "this page isn't available",
    "this content isn't available",
    "trang này không hiển thị",
    "trang này không khả dụng",
    "nội dung này hiện không hiển thị",
)

_RESTRICTED_MARKERS: Tuple[str, ...] = (
    "account restricted",
    "your account is restricted",
    "restrictions on your account",
    "has restrictions",
    "added a restriction",
    "can't post",
    "cannot post",
    "temporarily blocked",
    "action blocked",
    "you can't use this feature",
    "limit how often you can post",
    "try again later",
    "tài khoản bị hạn chế",
    "tài khoản của bạn đang bị hạn chế",
    "tạm thời bị chặn",
    "hạn chế tính năng",
    "không thể đăng",
    "bị khóa tính năng",
    "vi phạm tiêu chuẩn cộng đồng",
    "thử lại sau",
)

_HEALTHY_MARKERS: Tuple[str, ...] = (
    "no restrictions",
    "your account has no restrictions",
    "account status is good",
    "good news, no violations",
    "no violations to show",
    "không có hạn chế",
    "không bị hạn chế",
    "không có vi phạm",
    "tài khoản không bị hạn chế",
    "tài khoản của bạn ở trạng thái tốt",
)

_EXPIRY_PATTERN = re.compile(
    r"(?:until|ends on|expires on|available again on|try again after|hết hạn|đến ngày|đến lúc|tới ngày|mở lại vào)\s+([^\n.;]{3,60})",
    re.IGNORECASE,
)

_DURATION_PATTERN = re.compile(
    r"(\d+\s*(?:hours?|hrs?|giờ|tiếng|days?|ngày|minutes?|mins?|phút|weeks?|tuần))",
    re.IGNORECASE,
)


@dataclass
class PageCheckResult:
    """Inspection result for a single Facebook status/support page."""

    source: str
    url: str
    state: AccountRestrictionState
    timeframe_hint: Optional[str] = None
    snippet: str = ""
    screenshot_path: Optional[str] = None


@dataclass
class AccountStatusReport:
    """Aggregated read-only report across Account Status and Support Inbox pages."""

    overall_state: AccountRestrictionState
    timeframe_hint: Optional[str] = None
    pages: List[PageCheckResult] = field(default_factory=list)

    def format_summary(self) -> str:
        """Render a concise Vietnamese summary for CLI, GUI, and log output."""
        state_labels = {
            AccountRestrictionState.HEALTHY: "✅ BÌNH THƯỜNG (Không thấy thẻ hạn chế)",
            AccountRestrictionState.RESTRICTED: "🚨 ĐANG BỊ HẠN CHẾ / KHÓA TÍNH NĂNG",
            AccountRestrictionState.NEEDS_LOGIN: "🔑 CHƯA ĐĂNG NHẬP / CHECKPOINT",
            AccountRestrictionState.UNAVAILABLE: "⚠️ KHÔNG TRUY CẬP ĐƯỢC TRANG TRẠNG THÁI",
            AccountRestrictionState.UNKNOWN: "❓ CHƯA XÁC ĐỊNH RÕ (Xem snippet & ảnh chụp)",
        }
        lines = [
            f"Trạng thái tổng hợp: {state_labels.get(self.overall_state, self.overall_state.value)}",
            f"Thời hạn / Mốc mở : {self.timeframe_hint or 'Không thấy mốc giờ/ngày hiển thị trên trang'}",
        ]
        for page in self.pages:
            lines.append(f"\n[{page.source}] ({page.state.value}) - {page.url}")
            if page.timeframe_hint:
                lines.append(f"• Mốc thời gian: {page.timeframe_hint}")
            if page.snippet:
                lines.append(f"• Nội dung đọc được:\n{page.snippet}")
            if page.screenshot_path:
                lines.append(f"• Ảnh chụp: {page.screenshot_path}")
        return "\n".join(lines)


def _extract_timeframe_hint(raw_text: str) -> Optional[str]:
    """Extract duration or expiry phrase from status/support page text if present."""
    if not raw_text:
        return None
    expiry_match = _EXPIRY_PATTERN.search(raw_text)
    if expiry_match:
        return expiry_match.group(0).strip()
    duration_match = _DURATION_PATTERN.search(raw_text)
    if duration_match:
        return duration_match.group(1).strip()
    return None


def _build_relevant_snippet(raw_text: str, max_lines: int = 6, max_chars: int = 450) -> str:
    """Keep deduplicated meaningful lines, prioritizing lines with restriction/status cues."""
    raw_lines = [line.strip() for line in (raw_text or "").splitlines() if line.strip()]
    if not raw_lines:
        return ""

    deduped: List[str] = []
    seen = set()
    for line in raw_lines:
        key = line.lower()
        if key not in seen and len(line) > 2:
            seen.add(key)
            deduped.append(line)

    cues = _RESTRICTED_MARKERS + _HEALTHY_MARKERS + _UNAVAILABLE_MARKERS
    prioritized = [ln for ln in deduped if any(cue in ln.lower() for cue in cues)]
    selected = prioritized[:max_lines] if prioritized else deduped[:max_lines]

    text = "\n".join(selected)
    if len(text) > max_chars:
        return text[: max_chars - 3].rstrip() + "..."
    return text


def parse_account_status_text(
    raw_text: str,
    source: str = "Account Status",
    url: str = "",
) -> PageCheckResult:
    """Parse extracted page text into a normalized PageCheckResult."""
    normalized_url = (url or "").lower()
    normalized_text = (raw_text or "").lower()
    snippet = _build_relevant_snippet(raw_text)

    if any(m in normalized_url for m in _LOGIN_URL_MARKERS) or any(
        m in normalized_text for m in _LOGIN_TEXT_MARKERS
    ):
        return PageCheckResult(
            source=source,
            url=url,
            state=AccountRestrictionState.NEEDS_LOGIN,
            snippet=snippet,
        )

    # Strip healthy negation phrases first so "no restrictions" / "không bị hạn chế" cannot trigger restriction cues.
    scrubbed_text = normalized_text
    for healthy_phrase in _HEALTHY_MARKERS:
        scrubbed_text = scrubbed_text.replace(healthy_phrase, " ")

    if any(m in scrubbed_text for m in _RESTRICTED_MARKERS):
        return PageCheckResult(
            source=source,
            url=url,
            state=AccountRestrictionState.RESTRICTED,
            timeframe_hint=_extract_timeframe_hint(raw_text),
            snippet=snippet,
        )

    if any(m in normalized_text for m in _UNAVAILABLE_MARKERS):
        return PageCheckResult(
            source=source,
            url=url,
            state=AccountRestrictionState.UNAVAILABLE,
            snippet=snippet,
        )

    if any(m in normalized_text for m in _HEALTHY_MARKERS):
        return PageCheckResult(
            source=source,
            url=url,
            state=AccountRestrictionState.HEALTHY,
            snippet=snippet,
        )

    return PageCheckResult(
        source=source,
        url=url,
        state=AccountRestrictionState.UNKNOWN,
        snippet=snippet,
    )


def _sleep_interruptible(seconds: float, stop_event: Optional[Any]) -> bool:
    """Sleep in small steps; return True if interrupted by stop_event."""
    deadline = time.time() + max(0.0, seconds)
    while time.time() < deadline:
        if stop_event and stop_event.is_set():
            return True
        time.sleep(min(0.25, max(0.0, deadline - time.time())))
    return bool(stop_event and stop_event.is_set())


def _read_visible_body_text(driver: Any) -> str:
    """Read rendered body text cleanly across real WebDriver and test mocks."""
    try:
        body = driver.find_element(By.TAG_NAME, "body")
        if body is not None and isinstance(getattr(body, "text", None), str) and body.text.strip():
            return body.text
    except WebDriverException:
        pass
    try:
        script_text = driver.execute_script("return document.body ? document.body.innerText : '';")
        return script_text if isinstance(script_text, str) else ""
    except WebDriverException:
        return ""


def _resolve_overall_state(pages: Sequence[PageCheckResult]) -> AccountRestrictionState:
    """Aggregate individual page findings by highest operational severity."""
    states = {p.state for p in pages}
    for candidate in (
        AccountRestrictionState.RESTRICTED,
        AccountRestrictionState.NEEDS_LOGIN,
        AccountRestrictionState.HEALTHY,
    ):
        if candidate in states:
            return candidate
    if pages and states == {AccountRestrictionState.UNAVAILABLE}:
        return AccountRestrictionState.UNAVAILABLE
    return AccountRestrictionState.UNKNOWN


def inspect_account_pages(
    driver: Any,
    logger: logging.Logger,
    stop_event: Optional[Any] = None,
    screenshot_dir: Optional[Path] = None,
    wait_seconds: float = 4.0,
) -> AccountStatusReport:
    """Navigate Facebook Account Status & Support Inbox using an active driver (read-only)."""
    page_results: List[PageCheckResult] = []

    for source_name, slug, urls in ACCOUNT_STATUS_TARGETS:
        if stop_event and stop_event.is_set():
            logger.warning("🛑 Dừng kiểm tra trạng thái tài khoản theo yêu cầu.")
            break

        final_result: Optional[PageCheckResult] = None
        for idx, url in enumerate(urls):
            logger.info("🔎 Đang mở [%s]: %s", source_name, url)
            try:
                driver.get(url)
            except WebDriverException as err:
                logger.warning("⚠️ Không mở được %s (%s): %s", source_name, url, err)
                final_result = PageCheckResult(
                    source=source_name,
                    url=url,
                    state=AccountRestrictionState.UNAVAILABLE,
                    snippet=str(err),
                )
                continue

            if _sleep_interruptible(wait_seconds, stop_event):
                logger.warning("🛑 Dừng kiểm tra trong lúc chờ tải trang %s.", source_name)
                return AccountStatusReport(
                    overall_state=_resolve_overall_state(page_results),
                    pages=page_results,
                )

            current_url = getattr(driver, "current_url", url) or url
            body_text = _read_visible_body_text(driver)
            parsed = parse_account_status_text(body_text, source=source_name, url=current_url)
            final_result = parsed

            # Try fallback URL only when primary URL renders Facebook's unavailable page.
            if parsed.state == AccountRestrictionState.UNAVAILABLE and idx < len(urls) - 1:
                logger.info("↪️ %s không khả dụng ở URL chính, thử URL dự phòng...", source_name)
                continue
            break

        if final_result is not None:
            final_result.screenshot_path = capture_screenshot(
                driver,
                label=f"account_{slug}",
                target_dir=screenshot_dir,
            )
            page_results.append(final_result)
            logger.info(
                "📄 [%s] -> %s | Mốc thời gian: %s",
                final_result.source,
                final_result.state.value,
                final_result.timeframe_hint or "Không rõ",
            )

    timeframe = next((p.timeframe_hint for p in page_results if p.timeframe_hint), None)
    return AccountStatusReport(
        overall_state=_resolve_overall_state(page_results),
        timeframe_hint=timeframe,
        pages=page_results,
    )


def inspect_account_status(
    config: Any,
    logger: logging.Logger,
    stop_event: Optional[Any] = None,
) -> AccountStatusReport:
    """Launch managed Chrome profile, inspect Account Status & Support Inbox, and tear down."""
    if stop_event and stop_event.is_set():
        logger.warning("🛑 Dừng kiểm tra tài khoản theo yêu cầu (Stop Requested).")
        return AccountStatusReport(overall_state=AccountRestrictionState.UNKNOWN)

    screenshot_dir = getattr(config, "logs_dir", None)
    target_shot_dir = (Path(screenshot_dir) / "screenshots") if screenshot_dir else None

    with get_driver(config) as driver:
        return inspect_account_pages(
            driver,
            logger=logger,
            stop_event=stop_event,
            screenshot_dir=target_shot_dir,
        )
