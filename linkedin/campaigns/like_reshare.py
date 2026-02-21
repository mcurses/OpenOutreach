# campaigns/like_reshare.py
import logging

from linkedin.actions.post import open_post, ensure_like, ensure_reshare
from linkedin.db.posts import get_post, set_post_state
from linkedin.navigation.enums import PostAction, PostState
from linkedin.navigation.exceptions import SkipProfile

logger = logging.getLogger(__name__)


def process_post_row(
    session: "AccountSession",
    post_row: dict,
) -> PostState | None:
    share_url = post_row["share_url"]
    post_db = get_post(session, share_url)
    if post_db:
        current_state = PostState(post_db.state)
    else:
        current_state = PostState.DISCOVERED
    post_action = (post_row.get("post_action") or getattr(post_db, "post_action", None) or PostAction.LIKE_AND_RESHARE.value)
    post_action = str(post_action).strip().lower()
    if post_action not in {PostAction.LIKE_ONLY.value, PostAction.LIKE_AND_RESHARE.value}:
        post_action = PostAction.LIKE_AND_RESHARE.value

    logger.debug("Post state: %s %s action=%s", share_url, current_state.value, post_action)

    new_state = None
    match current_state:
        case PostState.COMPLETED | PostState.FAILED:
            return None
        case PostState.DISCOVERED:
            open_post(session, share_url)
            ensure_like(session)
            if post_action == PostAction.LIKE_ONLY.value:
                new_state = PostState.COMPLETED
            else:
                new_state = PostState.LIKED
        case PostState.LIKED:
            if post_action == PostAction.LIKE_ONLY.value:
                new_state = PostState.COMPLETED
            else:
                open_post(session, share_url)
                ensure_reshare(session)
                new_state = PostState.RESHARED
        case PostState.RESHARED:
            new_state = PostState.COMPLETED
        case _:
            new_state = PostState.FAILED

    set_post_state(session, share_url, new_state.value)
    return new_state


def process_posts(session: "AccountSession", posts: list[dict]):
    for post in posts:
        continue_same_post = True
        while continue_same_post:
            try:
                new_state = process_post_row(session=session, post_row=post)
                continue_same_post = new_state in {PostState.LIKED, PostState.RESHARED}
            except SkipProfile as e:
                share_url = post["share_url"]
                logger.info("Skipping post: %s reason: %s", share_url, e)
                set_post_state(session, share_url, PostState.FAILED.value, failure_reason=str(e))
                continue_same_post = False
            except Exception as e:
                share_url = post["share_url"]
                logger.exception("Post processing crashed: %s", share_url)
                set_post_state(session, share_url, PostState.FAILED.value, failure_reason=f"Unhandled error: {e}")
                continue_same_post = False
