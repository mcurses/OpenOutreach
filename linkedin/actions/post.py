# linkedin/actions/post.py
import logging
import re
import time

from linkedin.navigation.utils import first_matching, goto_page
from linkedin.navigation.exceptions import SkipProfile

logger = logging.getLogger(__name__)

SELECTORS = {
    "like_buttons": [
        'button[aria-label*="Mit „Gefällt mir“ reagieren"]',
        'button:has-text("Gefällt mir")',
        'button[aria-label^="Like"]',
        'button[aria-label*=" Like"]',
        'button[aria-label*="Like this"]',
        'button[aria-label*="Unlike"]',
        'button[aria-label*="Remove reaction"]',
        'button[aria-label*="Gefällt mir nicht"]',
    ],
    "repost_buttons": [
        'button:has-text("Reposten")',
        'button:has-text("Erneut posten")',
        'button[aria-label^="Repost"]',
        'button[aria-label*="Erneut posten"]',
        'button[aria-label*="reposten"]',
        'button[aria-label*=" Repost"]',
        'button[aria-label*="Repost this"]',
    ],
    "repost_menu_item": [
        'div[role="button"]:has-text("Direkt teilen")',
        'div[role="button"]:has-text("Jetzt teilen")',
        'div[role="menuitem"]:has-text("Direkt teilen")',
        'div[role="menuitem"]:has-text("Jetzt teilen")',
        'div[role="button"]:has-text("Share now")',
        'div[role="menuitem"]:has-text("Ohne Kommentar teilen")',
        'div[role="menuitem"]:has-text("Ohne Kommentar erneut posten")',
        'div[role="menuitem"]:has-text("Erneut posten")',
        'div[role="menuitem"]:has-text("Repost without your thoughts")',
        'div[role="menuitem"]:has-text("Repost")',
        'button:has-text("Ohne Kommentar teilen")',
        'button:has-text("Ohne Kommentar erneut posten")',
        'button:has-text("Erneut posten")',
        'button:has-text("Repost without your thoughts")',
        'button:has-text("Repost without your thoughts")',
        'button:has-text("Direkt teilen")',
        'button:has-text("Jetzt teilen")',
    ],
    "undo_repost_menu_item": [
        'div[role="menuitem"]:has-text("Repost zurückgängig machen")',
        'div[role="menuitem"]:has-text("Erneut posten rückgängig machen")',
        'div[role="menuitem"]:has-text("Undo repost")',
        'button:has-text("Repost zurückgängig machen")',
        'button:has-text("Erneut posten rückgängig machen")',
        'button:has-text("Undo repost")',
    ],
    "success_toast": [
        'div[role="alert"]:has-text("Reposten erfolgreich")',
        'div[role="alert"]:has-text("Erneut gepostet")',
        'div[role="alert"]:has-text("reposted")',
        'div[role="alert"]:has-text("repostet")',
        'div[role="status"]:has-text("reposted")',
        'div[role="status"]:has-text("repostet")',
    ],
    "error_toast": [
        'div[role="alert"]:has-text("Fehler")',
        'div[role="alert"]:has-text("nicht möglich")',
        'div[role="alert"]:has-text("try again")',
        'div[data-test-artdeco-toast-item-type="error"]',
    ],
    "already_reshared_toast": [
        'div[role="alert"]:has-text("Dieser Beitrag wurde bereits erstellt")',
        'div[role="alert"]:has-text("bereits erstellt")',
        'div[role="alert"]:has-text("already reposted")',
        'div[role="alert"]:has-text("already shared")',
        'div[role="status"]:has-text("bereits erstellt")',
        'div[role="status"]:has-text("already reposted")',
    ],
    "reshare_confirm_button": [
        'button:has-text("Ohne Kommentar teilen")',
        'button:has-text("Ohne Kommentar erneut posten")',
        'button:has-text("Erneut posten")',
        'button:has-text("Repost without your thoughts")',
        'button:has-text("Share without your thoughts")',
        'div[role="button"]:has-text("Ohne Kommentar teilen")',
    ],
}


def open_post(session: "AccountSession", share_url: str):
    goto_page(
        session=session,
        action=lambda: session.page.goto(share_url),
        expected_url_pattern="linkedin.com",
        error_message="Failed to reach LinkedIn post",
        to_scrape=False,
    )


def _get_like_button(session):
    return _first_visible_matching(session.page, SELECTORS["like_buttons"])


def _get_repost_button(session):
    candidates = _all_visible_matching(session.page, SELECTORS["repost_buttons"])
    if not candidates:
        return None
    for candidate in candidates:
        if _looks_like_repost_action_button(candidate):
            return candidate
    return None


def _first_visible_matching(page, selectors: list[str]):
    for selector in selectors:
        locator = page.locator(selector)
        count = locator.count()
        if count == 0:
            continue
        for idx in range(count):
            candidate = locator.nth(idx)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    return candidate
            except Exception:
                continue
    # Keep old fallback behavior if visibility checks fail.
    return first_matching(page, selectors)


def _all_visible_matching(page, selectors: list[str]) -> list:
    matches = []
    for selector in selectors:
        locator = page.locator(selector)
        count = locator.count()
        if count == 0:
            continue
        for idx in range(count):
            candidate = locator.nth(idx)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    matches.append(candidate)
            except Exception:
                continue
    return matches


def _looks_like_repost_action_button(locator) -> bool:
    label = _aria_label(locator).strip().lower()
    text = (locator.inner_text() or "").strip().lower()
    payload = f"{label} {text}".strip()
    if not payload:
        return False

    action_signals = [
        "repost",
        "erneut posten",
        "reposten",
        "ohne kommentar teilen",
        "share now",
    ]
    if not any(signal in payload for signal in action_signals):
        return False

    # Real repost action controls expose toggle state; counter controls usually do not.
    if locator.get_attribute("aria-pressed") is None:
        return False

    # Avoid counter-style controls like "17 reposts" that open reshare lists.
    if re.fullmatch(r"\d+\s+(reposts?|shares?)", payload):
        return False
    if "who reposted" in payload or "who shared" in payload:
        return False
    if "people reposted" in payload or "people shared" in payload:
        return False
    return True


def _is_pressed(locator) -> bool:
    if locator is None:
        return False
    pressed = locator.get_attribute("aria-pressed")
    return pressed == "true"


def _aria_label(locator) -> str:
    if locator is None:
        return ""
    label = locator.get_attribute("aria-label")
    return label or ""


def _is_reshared(session: "AccountSession") -> bool:
    btn = _get_repost_button(session)
    if btn is None:
        return False

    label = _aria_label(btn).lower()
    text = (btn.inner_text() or "").lower()
    signals = [
        "reposted",
        "reposted successfully",
        "undo repost",
        "repost rückgängig machen",
        "erneut gepostet",
        "erneut veröffentlichen rückgängig",
        "repost zurück",
        "undo reposting",
    ]
    return _is_pressed(btn) or any(signal in label or signal in text for signal in signals)


def _has_reshare_success_toast(session: "AccountSession", timeout_s: float = 6.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for selector in SELECTORS["success_toast"]:
            locator = session.page.locator(selector)
            if locator.count() > 0:
                try:
                    if locator.first.is_visible():
                        return True
                except Exception:
                    return True
        time.sleep(0.2)
    return False


def _has_reshare_error_toast(session: "AccountSession", timeout_s: float = 3.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for selector in SELECTORS["error_toast"]:
            locator = session.page.locator(selector)
            if locator.count() > 0:
                try:
                    if locator.first.is_visible():
                        return True
                except Exception:
                    return True
        time.sleep(0.2)
    return False


def _has_already_reshared_toast(session: "AccountSession", timeout_s: float = 4.0) -> bool:
    text_re = re.compile(
        r"dieser beitrag wurde bereits erstellt|bereits erstellt|already reposted|already shared",
        re.I,
    )
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for selector in SELECTORS["already_reshared_toast"]:
            locator = session.page.locator(selector)
            if locator.count() > 0:
                try:
                    if locator.first.is_visible():
                        return True
                except Exception:
                    return True
        # Fallback for LinkedIn toast variants without stable role attributes.
        loose = session.page.get_by_text(text_re)
        if loose.count() > 0:
            try:
                if loose.first.is_visible():
                    return True
            except Exception:
                return True
        time.sleep(0.2)
    return False


def _click_repost_menu_action(session: "AccountSession") -> bool:
    action_name = re.compile(
        r"ohne kommentar|erneut posten|direkt teilen|jetzt teilen|share now|repost without your thoughts|repost$",
        re.I,
    )
    role_candidates = [
        session.page.get_by_role("menuitem", name=action_name),
        session.page.get_by_role("button", name=action_name),
    ]
    for locator in role_candidates:
        count = locator.count()
        for idx in range(count):
            candidate = locator.nth(idx)
            try:
                if not candidate.is_visible() or not candidate.is_enabled():
                    continue
                candidate.click()
                return True
            except Exception:
                continue

    menu_item = _first_visible_matching(session.page, SELECTORS["repost_menu_item"])
    if menu_item is not None:
        try:
            menu_item.click()
            return True
        except Exception:
            return False
    return False


def _repost_menu_visible(session: "AccountSession") -> bool:
    if _menu_shows_undo_repost(session):
        return True
    menu_item = _first_visible_matching(session.page, SELECTORS["repost_menu_item"])
    return menu_item is not None


def _reshare_dialog_indicator_visible(session: "AccountSession") -> bool:
    dialog = session.page.get_by_role("dialog")
    count = dialog.count()
    if count == 0:
        return False
    patterns = [
        r"you reshared this",
        r"reshared this",
        r"erneut gepostet",
        r"hat dies repostet",
        r"hat diesen beitrag geteilt",
        r"hat diesen post geteilt",
    ]
    indicator_re = re.compile("|".join(patterns), re.I)
    for idx in range(count):
        entry = dialog.nth(idx)
        try:
            if not entry.is_visible():
                continue
            text = (entry.inner_text() or "").strip()
            if text and indicator_re.search(text):
                return True
        except Exception:
            continue
    return False


def _close_active_overlay(session: "AccountSession"):
    try:
        session.page.keyboard.press("Escape")
    except Exception:
        pass


def _verify_reshare_state(session: "AccountSession", timeout_s: float = 6.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _is_reshared(session):
            return True

        if _has_already_reshared_toast(session, timeout_s=0.4):
            _close_active_overlay(session)
            return True

        if _reshare_dialog_indicator_visible(session):
            _close_active_overlay(session)
            return True

        repost_btn = _get_repost_button(session)
        if repost_btn is not None:
            try:
                repost_btn.click()
                session.wait(to_scrape=False)
                if _reshare_dialog_indicator_visible(session):
                    _close_active_overlay(session)
                    return True
                if _menu_shows_undo_repost(session):
                    _close_active_overlay(session)
                    return True
            finally:
                _close_active_overlay(session)
        time.sleep(0.25)
    return False


def _menu_shows_undo_repost(session: "AccountSession") -> bool:
    for selector in SELECTORS["undo_repost_menu_item"]:
        locator = session.page.locator(selector)
        count = locator.count()
        for idx in range(count):
            candidate = locator.nth(idx)
            try:
                if candidate.is_visible():
                    return True
            except Exception:
                continue
    return False


def _click_reshare_confirm_if_present(session: "AccountSession", timeout_s: float = 4.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        confirm = _first_visible_matching(session.page, SELECTORS["reshare_confirm_button"])
        if confirm is not None:
            confirm.click()
            return True
        time.sleep(0.2)
    return False


def ensure_like(session: "AccountSession") -> bool:
    session.wait(to_scrape=False)
    btn = _get_like_button(session)
    if btn is None:
        raise SkipProfile("Like button not found")

    label = _aria_label(btn).lower()
    if _is_pressed(btn) or "unlike" in label or "remove reaction" in label:
        logger.info("Post already liked")
        return False

    btn.click()
    session.wait(to_scrape=False)
    logger.info("Post liked")
    return True


def ensure_reshare(session: "AccountSession") -> bool:
    session.wait(to_scrape=False)
    repost_buttons = _all_visible_matching(session.page, SELECTORS["repost_buttons"])
    if not repost_buttons:
        raise SkipProfile("Repost button not found")

    if _is_reshared(session):
        logger.info("Post already reshared")
        return False

    # Prioritize controls that look like a direct repost action, then try all candidates.
    prioritized_buttons = sorted(
        repost_buttons,
        key=lambda loc: 0 if _looks_like_repost_action_button(loc) else 1,
    )
    for btn in prioritized_buttons:
        btn.click()
        session.wait(to_scrape=False)

        if _has_already_reshared_toast(session, timeout_s=1.2) or _reshare_dialog_indicator_visible(session):
            _close_active_overlay(session)
            logger.info("Post already reshared (detected via toast/dialog)")
            return False

        # If the menu already offers "undo repost", the post was previously reshared.
        if _menu_shows_undo_repost(session):
            _close_active_overlay(session)
            logger.info("Post already reshared (detected via menu state)")
            return False

        if not _repost_menu_visible(session):
            # Wrong control (e.g., repost counter modal); try next candidate.
            _close_active_overlay(session)
            continue

        action_clicked = _click_repost_menu_action(session)
        if not action_clicked:
            _close_active_overlay(session)
            continue

        session.wait(to_scrape=False)
        _click_reshare_confirm_if_present(session)
        session.wait(to_scrape=False)

        if _verify_reshare_state(session) or _has_reshare_success_toast(session):
            logger.info("Post reshared")
            return True

        if _has_reshare_error_toast(session):
            break

        _close_active_overlay(session)

    raise SkipProfile("Repost action not completed (no confirmation detected)")
