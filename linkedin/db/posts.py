# linkedin/db/posts.py
import logging
import re
from typing import List, Optional
from urllib.parse import urlparse, urlunparse

from linkedin.db.models import Post
from linkedin.navigation.enums import PostAction, PostState

logger = logging.getLogger(__name__)

_ACTIVITY_URN_RE = re.compile(r"urn:li:activity:\d+")


def normalize_share_url(url: str) -> str:
    if not url:
        raise ValueError("Empty URL")

    raw = url.strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    if "://" not in raw:
        raw = "https://" + raw

    parsed = urlparse(raw)
    if "linkedin.com" not in parsed.netloc:
        raise ValueError(f"Not a LinkedIn URL: {url!r}")

    scheme = "https"
    netloc = parsed.netloc
    path = parsed.path or "/"

    # Normalize common feed update URLs to include trailing slash
    if "urn:li:activity:" in path and not path.endswith("/"):
        path = path + "/"

    return urlunparse((scheme, netloc, path, "", "", ""))


def extract_activity_urn(url: str) -> Optional[str]:
    if not url:
        return None
    match = _ACTIVITY_URN_RE.search(url)
    return match.group(0) if match else None


def normalize_signal_group(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    return cleaned or None


def _normalize_post_action(value: str | None) -> str:
    cleaned = str(value or PostAction.LIKE_AND_RESHARE.value).strip().lower()
    if cleaned not in {PostAction.LIKE_ONLY.value, PostAction.LIKE_AND_RESHARE.value}:
        return PostAction.LIKE_AND_RESHARE.value
    return cleaned


def _action_priority(value: str | None) -> int:
    action = _normalize_post_action(value)
    if action == PostAction.LIKE_AND_RESHARE.value:
        return 2
    return 1


def add_posts(session: "AccountSession", posts: List[dict]):
    if not posts:
        return

    normalized: dict[str, dict] = {}
    for post in posts:
        url = post.get("share_url")
        if not url:
            continue
        try:
            clean = normalize_share_url(url)
        except Exception as e:
            logger.warning("Invalid share URL, skipping: %s (%s)", url, e)
            continue

        candidate = {
            "share_url": clean,
            "activity_urn": extract_activity_urn(clean),
            "signal_group": normalize_signal_group(post.get("signal_group")),
            "post_action": _normalize_post_action(post.get("post_action")),
        }
        existing = normalized.get(clean)
        if existing is None:
            normalized[clean] = candidate
            continue

        # Duplicate URL policy: "like_and_reshare" wins over "like_only".
        if _action_priority(candidate["post_action"]) > _action_priority(existing["post_action"]):
            normalized[clean] = candidate
        elif not existing.get("signal_group") and candidate.get("signal_group"):
            existing["signal_group"] = candidate["signal_group"]

    if not normalized:
        return

    db = session.db_session
    discovered = 0
    for share_url, data in normalized.items():
        row = db.get(Post, share_url)
        if row is None:
            row = Post(
                share_url=share_url,
                activity_urn=data["activity_urn"],
                signal_group=data["signal_group"],
                post_action=data["post_action"],
            )
            db.add(row)
            discovered += 1
            continue

        if not row.activity_urn and data["activity_urn"]:
            row.activity_urn = data["activity_urn"]
        if not row.signal_group and data["signal_group"]:
            row.signal_group = data["signal_group"]
        if _action_priority(data["post_action"]) > _action_priority(row.post_action):
            row.post_action = data["post_action"]
            # Upgrade path: if previously completed as like_only, resume from liked and do reshare next run.
            if row.state == PostState.COMPLETED.value:
                row.state = PostState.LIKED.value

    db.commit()
    logger.debug("Discovered %d unique post URLs", discovered)


def add_post_urls(session: "AccountSession", urls: List[str]):
    to_insert = [
        {
            "share_url": clean,
            "post_action": PostAction.LIKE_AND_RESHARE.value,
        }
        for clean in urls
    ]
    add_posts(session, to_insert)


def get_next_share_urls(session: "AccountSession", limit: int = 1) -> List[str]:
    rows = (
        session.db_session
        .query(Post.share_url)
        .filter(Post.state == PostState.DISCOVERED.value)
        .limit(limit)
        .all()
    )
    return [row.share_url for row in rows]


def get_post(session: "AccountSession", share_url: str) -> Optional[Post]:
    return session.db_session.get(Post, share_url)


def set_post_state(
    session: "AccountSession",
    share_url: str,
    new_state: str,
    failure_reason: Optional[str] = None,
):
    db = session.db_session
    row = db.get(Post, share_url)
    if not row:
        row = Post(
            share_url=share_url,
            state=new_state,
            failure_reason=failure_reason,
            post_action=PostAction.LIKE_AND_RESHARE.value,
        )
        db.add(row)
    else:
        row.state = new_state
        row.failure_reason = failure_reason

    if new_state != PostState.FAILED.value:
        row.failure_reason = None
    db.commit()

    if row.failure_reason:
        logger.info("%s %s (%s)", share_url, new_state.upper(), row.failure_reason)
    else:
        logger.info("%s %s", share_url, new_state.upper())
