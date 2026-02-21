# linkedin/actions/network_connect.py
import logging

from linkedin.db.network_connect_stats import record_connect_event
from linkedin.navigation.exceptions import ReachedConnectionLimit
from linkedin.navigation.utils import goto_page

logger = logging.getLogger(__name__)

LINKEDIN_MYNETWORK_URL = "https://www.linkedin.com/mynetwork/"

SELECTORS = {
    "connect_buttons": [
        'button:has-text("Connect")',
        'button:has-text("Vernetzen")',
        'button[aria-label*="to connect"]',
        'button[aria-label*="Vernetzen"]',
    ],
    "show_all_buttons": [
        'a:has-text("Show all")',
        'button:has-text("Show all")',
        'a:has-text("Alle anzeigen")',
        'button:has-text("Alle anzeigen")',
    ],
    "overlay_roots": [
        '.artdeco-dropdown__content',
        '[role="dialog"]',
        '.artdeco-modal__content',
        '.artdeco-modal',
    ],
    "weekly_limit": [
        'div[class*="ip-fuse-limit-alert__warning"]',
        'div:has-text("weekly invitation limit")',
        'div:has-text("wöchentliche Einladungslimit")',
        'div[data-test-artdeco-toast-item-type="error"]:has-text("limit")',
    ],
}
RECENT_ACTIVITY_TEXT_MARKERS = [
    "people you may know based on your recent activity",
    "based on your recent activity",
    "aufgrund ihrer aktuellen aktivitäten kennen könnten",
    "aufgrund ihrer aktuellen aktivitäten",
]


def open_my_network(session: "AccountSession"):
    goto_page(
        session=session,
        action=lambda: session.page.goto(LINKEDIN_MYNETWORK_URL),
        expected_url_pattern="/mynetwork",
        timeout=20_000,
        error_message="Failed to reach LinkedIn My Network",
        to_scrape=False,
    )


def _check_weekly_limit(session: "AccountSession"):
    for selector in SELECTORS["weekly_limit"]:
        if session.page.locator(selector).count() > 0:
            raise ReachedConnectionLimit("Weekly connection limit reached")


def _get_recent_activity_container(session: "AccountSession"):
    page = session.page
    sections = page.locator("section")
    best = None
    best_score = -1

    for idx in range(min(sections.count(), 120)):
        section = sections.nth(idx)
        try:
            if not section.is_visible():
                continue
            text = (section.inner_text() or "").lower()
        except Exception:
            continue

        score = sum(1 for marker in RECENT_ACTIVITY_TEXT_MARKERS if marker in text)
        if score <= 0:
            continue

        has_show_all = False
        for selector in SELECTORS["show_all_buttons"]:
            if section.locator(selector).count() > 0:
                has_show_all = True
                break
        if not has_show_all:
            continue

        if score > best_score:
            best = section
            best_score = score

    if best is not None:
        return best
    return None


def _is_recent_activity_text(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in RECENT_ACTIVITY_TEXT_MARKERS)


def _find_show_all_button_in_recent_activity(session: "AccountSession"):
    container = _get_recent_activity_container(session)
    if container is None:
        return None, ""

    section_text = (container.inner_text() or "").strip().replace("\n", " ")
    for selector in SELECTORS["show_all_buttons"]:
        btn = container.locator(selector).first
        try:
            if btn.count() == 0 or not btn.is_visible():
                continue
            return btn, section_text
        except Exception:
            continue
    return None, ""


def _get_active_overlay_root(session: "AccountSession"):
    """
    Return a visible overlay container that currently holds connect buttons.
    """
    page = session.page
    for root_selector in SELECTORS["overlay_roots"]:
        roots = page.locator(root_selector)
        for idx in range(roots.count()):
            root = roots.nth(idx)
            try:
                if not root.is_visible():
                    continue
            except Exception:
                continue

            for connect_selector in SELECTORS["connect_buttons"]:
                if root.locator(connect_selector).count() > 0:
                    return root
    return None


def _get_scrollable_connect_root(session: "AccountSession"):
    """
    Return the best visible scrollable container that contains connect buttons.
    Used for /mynetwork/grow style pages where scrolling must happen inside list container.
    """
    page = session.page
    candidates = page.locator("div, section")
    best = None
    best_score = -1

    total = min(candidates.count(), 500)
    for idx in range(total):
        el = candidates.nth(idx)
        try:
            if not el.is_visible():
                continue
            overflow_y = el.evaluate("e => getComputedStyle(e).overflowY")
            scroll_height = el.evaluate("e => e.scrollHeight")
            client_height = el.evaluate("e => e.clientHeight")
        except Exception:
            continue

        if overflow_y not in {"auto", "scroll"}:
            continue
        if scroll_height <= client_height:
            continue

        connect_count = 0
        for connect_selector in SELECTORS["connect_buttons"]:
            connect_count += el.locator(connect_selector).count()
        if connect_count <= 0:
            continue

        score = connect_count
        if score > best_score:
            best = el
            best_score = score

    return best


def open_suggestions_show_all(session: "AccountSession") -> bool:
    """
    Open the expanded suggestions view if a Show all/Alle anzeigen control exists.
    Returns True when clicked.
    """
    btn, section_text = _find_show_all_button_in_recent_activity(session)
    if btn is None:
        logger.info("No Show all button found in recent-activity section")
        return False

    # Baseline before click: how many visible connect buttons we can see now.
    before_visible = 0
    for selector in SELECTORS["connect_buttons"]:
        loc = session.page.locator(selector)
        before_visible += min(loc.count(), 100)

    try:
        btn.scroll_into_view_if_needed()
    except Exception:
        pass

    clicked = False
    for attempt in (1, 2):
        try:
            if attempt == 1:
                btn.click()
            else:
                btn.click(force=True)
            clicked = True
            session.wait(to_scrape=False)
            break
        except Exception as e:
            logger.debug("Show all click attempt %d failed: %s", attempt, e)
            continue

    if not clicked:
        logger.info("Failed clicking Show all in recent-activity section")
        return False

    # verify that click changed UI state (not just URL):
    # - show-all button disappears, OR
    # - number of visible connect buttons increases beyond preview range.
    opened = False
    for _ in range(12):
        session.page.wait_for_timeout(500)
        if not btn.is_visible():
            opened = True
            break
        after_visible = 0
        for selector in SELECTORS["connect_buttons"]:
            loc = session.page.locator(selector)
            after_visible += min(loc.count(), 200)
        if after_visible > max(before_visible + 2, 8):
            opened = True
            break

    if opened:
        logger.info("Clicked Show all in recent-activity section: %s", section_text[:120])
        return True

    logger.info("Show all click did not open expanded recent-activity list")
    return False


def click_connect_buttons_in_suggestions(session: "AccountSession", max_clicks: int) -> int:
    """
    Click up to `max_clicks` connect buttons in the target suggestions section.
    Returns how many clicks were performed in this pass.
    """
    if max_clicks <= 0:
        return 0

    container = (
        _get_active_overlay_root(session)
        or _get_scrollable_connect_root(session)
        or _get_recent_activity_container(session)
    )
    if container is None:
        return 0

    clicked = 0
    idle_rounds = 0

    while clicked < max_clicks:
        candidate = None
        for selector in SELECTORS["connect_buttons"]:
            loc = container.locator(selector)
            for idx in range(min(loc.count(), 30)):
                btn = loc.nth(idx)
                try:
                    if btn.is_visible() and btn.is_enabled():
                        candidate = btn
                        break
                except Exception:
                    continue
            if candidate is not None:
                break

        if candidate is None:
            idle_rounds += 1
            if idle_rounds >= 2:
                break
            session.wait(to_scrape=False)
            continue

        try:
            candidate.click()
            clicked += 1
            record_connect_event(session)
            session.wait(to_scrape=False)
            _check_weekly_limit(session)
            idle_rounds = 0
        except ReachedConnectionLimit:
            raise
        except Exception as e:
            logger.debug("Connect click failed: %s", e)
            idle_rounds += 1
            if idle_rounds >= 3:
                break

    return clicked


def scroll_suggestions(session: "AccountSession"):
    overlay = _get_active_overlay_root(session)
    if overlay is not None:
        logger.info("Scrolling active overlay container")
        overlay.evaluate("el => { el.scrollTop = el.scrollTop + Math.max(600, el.clientHeight * 0.9); }")
    else:
        # Find first visible Connect/Vernetzen button and scroll its nearest scrollable ancestor.
        scrolled_mode = session.page.evaluate(
            """() => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const s = getComputedStyle(el);
                    const r = el.getBoundingClientRect();
                    return s.visibility !== "hidden" && s.display !== "none" && r.width > 0 && r.height > 0;
                };
                const buttons = [...document.querySelectorAll("button")].filter((b) => {
                    if (!isVisible(b)) return false;
                    const t = (b.innerText || b.textContent || "").toLowerCase();
                    const a = (b.getAttribute("aria-label") || "").toLowerCase();
                    return t.includes("vernetzen") || t.includes("connect") || a.includes("to connect") || a.includes("vernetzen");
                });
                const targetBtn = buttons[0];
                if (targetBtn) {
                    let node = targetBtn.parentElement;
                    while (node) {
                        const s = getComputedStyle(node);
                        const canScroll = (s.overflowY === "auto" || s.overflowY === "scroll") && node.scrollHeight > node.clientHeight + 20;
                        if (canScroll) {
                            node.scrollTop = node.scrollTop + Math.max(600, node.clientHeight * 0.9);
                            return "container";
                        }
                        node = node.parentElement;
                    }
                }
                window.scrollBy(0, 2000);
                return "page";
            }"""
        )
        if scrolled_mode == "container":
            logger.info("Scrolling connect list container")
        else:
            logger.info("Scrolling page fallback")
    session.wait(to_scrape=False)
