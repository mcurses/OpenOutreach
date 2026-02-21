# linkedin/network_connect_launcher.py
import logging
from typing import Optional

from linkedin.campaigns.network_connect import process_network_suggestions
from linkedin.conf import get_first_active_account
from linkedin.sessions.registry import get_session

logger = logging.getLogger(__name__)


def launch_network_connect_campaign(handle: Optional[str] = None):
    if handle is None:
        handle = get_first_active_account()
        if handle is None:
            raise RuntimeError(
                "No handle provided and no active accounts found in assets/accounts.secrets.yaml. "
                "Please either pass a handle explicitly or add at least one active account."
            )
        logger.info("No handle chosen -> auto-picking the boss account: @%s", handle)

    session = get_session(handle=handle)
    session.ensure_browser()

    logger.info("Launching network connect campaign -> running as @%s", handle)
    process_network_suggestions(session=session)
