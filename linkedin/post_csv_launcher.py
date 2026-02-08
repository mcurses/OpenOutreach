# linkedin/post_csv_launcher.py
import logging
from pathlib import Path
from typing import Optional

import pandas as pd

from linkedin.campaigns.like_reshare import process_posts
from linkedin.conf import get_first_active_account
from linkedin.db.posts import add_post_urls, normalize_share_url
from linkedin.sessions.registry import get_session

logger = logging.getLogger(__name__)


def load_posts_df(csv_path: Path | str):
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    df = pd.read_csv(csv_path)

    possible_cols = ["url", "share_url", "post_url"]
    url_column = next(
        (col for col in df.columns if col.lower() in [c.lower() for c in possible_cols]),
        None,
    )

    if url_column is None:
        raise ValueError(f"No URL column found. Available: {list(df.columns)}")

    urls_df = (
        df[[url_column]]
        .astype(str)
        .apply(lambda col: col.str.strip())
        .replace({"nan": None, "<NA>": None})
        .dropna()
        .drop_duplicates()
    )

    normalized_urls = []
    invalid_count = 0
    for raw_url in urls_df[url_column].tolist():
        try:
            normalized_urls.append(normalize_share_url(raw_url))
        except ValueError:
            invalid_count += 1
            logger.warning("Skipping invalid post URL: %s", raw_url)

    posts_df = pd.DataFrame({"share_url": normalized_urls}).drop_duplicates()

    dropped = len(urls_df) - len(posts_df) - invalid_count
    if dropped:
        logger.info("Dropped %d duplicate post URL(s) after normalization", dropped)
    if invalid_count:
        logger.info("Dropped %d invalid post URL(s)", invalid_count)

    logger.debug("First 10 rows of %s:\n%s", csv_path.name, posts_df.head(10).to_string(index=False))
    logger.info("Loaded %d LinkedIn post URLs", len(posts_df))
    return posts_df


def launch_like_reshare_campaign(handle: Optional[str] = None):
    if handle is None:
        handle = get_first_active_account()
        if handle is None:
            raise RuntimeError(
                "No handle provided and no active accounts found in assets/accounts.secrets.yaml. "
                "Please either pass a handle explicitly or add at least one active account."
            )
        logger.info("No handle chosen -> auto-picking the boss account: @%s", handle)

    session = get_session(handle=handle)
    input_csv = session.account_cfg.get("post_input_csv")
    if not input_csv:
        raise ValueError(
            f"Missing 'post_input_csv' for account '{handle}'. "
            "Add it to assets/accounts.secrets.yaml."
        )

    logger.info("Launching post campaign -> running as @%s | CSV: %s", handle, input_csv)
    posts_df = load_posts_df(input_csv)
    add_post_urls(session, posts_df["share_url"].tolist())
    posts = posts_df.to_dict(orient="records")
    logger.info("Loaded %d posts from CSV - ready to like + reshare", len(posts))

    session.ensure_browser()
    process_posts(session, posts)
