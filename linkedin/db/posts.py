# linkedin/db/posts.py
import logging
import re
from typing import List, Optional
from urllib.parse import urlparse, urlunparse

from linkedin.db.models import Post
from linkedin.navigation.enums import PostState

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


def add_post_urls(session: "AccountSession", urls: List[str]):
    if not urls:
        return

    normalized = []
    for url in urls:
        try:
            clean = normalize_share_url(url)
        except Exception as e:
            logger.warning("Invalid share URL, skipping: %s (%s)", url, e)
            continue
        normalized.append(clean)

    if not normalized:
        return

    to_insert = [
        {
            "share_url": clean,
            "activity_urn": extract_activity_urn(clean),
        }
        for clean in set(normalized)
    ]

    db = session.db_session
    db.execute(
        Post.__table__.insert()
        .prefix_with("OR IGNORE")
        .values(to_insert)
    )
    db.commit()

    logger.debug("Discovered %d unique post URLs", len(to_insert))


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
        row = Post(share_url=share_url, state=new_state, failure_reason=failure_reason)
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
