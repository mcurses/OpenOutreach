# linkedin/campaigns/network_connect.py
import logging

from linkedin.actions.network_connect import (
    click_connect_buttons_in_suggestions,
    open_my_network,
    open_suggestions_show_all,
    scroll_suggestions,
)
from linkedin.db.network_connect_stats import get_connect_stats
from linkedin.navigation.exceptions import ReachedConnectionLimit

logger = logging.getLogger(__name__)


def process_network_suggestions(
    session: "AccountSession",
    max_connects: int = 500,
    max_scrolls_without_progress: int = 8,
) -> int:
    """
    Connect through "People you may know..." suggestions until weekly limit
    is reached or no more connect buttons are found after several scrolls.
    """
    open_my_network(session)
    expanded = open_suggestions_show_all(session)
    if expanded:
        logger.info("Opened expanded suggestions view via Show all")
    else:
        logger.error("Aborting: could not open expanded recent-activity suggestions")
        return 0

    total_clicked = 0
    stagnant_scrolls = 0

    while total_clicked < max_connects:
        remaining = max_connects - total_clicked
        try:
            clicked = click_connect_buttons_in_suggestions(session, remaining)
        except ReachedConnectionLimit:
            logger.info("Stopped: weekly invitation limit reached")
            break

        if clicked > 0:
            total_clicked += clicked
            stagnant_scrolls = 0
            logger.info("Connected %d profile(s) in this pass | total=%d", clicked, total_clicked)
            continue

        scroll_suggestions(session)
        if stagnant_scrolls == 1:
            # Some UIs lazy-render the section controls after first scroll.
            open_suggestions_show_all(session)
        stagnant_scrolls += 1
        logger.info("No connect button clicked, scrolling (%d/%d)", stagnant_scrolls, max_scrolls_without_progress)
        if stagnant_scrolls >= max_scrolls_without_progress:
            logger.info("Stopped: no more connect opportunities detected")
            break

    logger.info("Network connect campaign finished | total connects=%d", total_clicked)
    stats = get_connect_stats(session)
    logger.info(
        "Connected stats | day=%d week=%d month=%d total=%d",
        stats["day"], stats["week"], stats["month"], stats["total"]
    )
    return total_clicked
