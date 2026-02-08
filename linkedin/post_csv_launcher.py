# linkedin/post_csv_launcher.py
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from linkedin.campaigns.like_reshare import process_posts
from linkedin.conf import get_first_active_account
from linkedin.db.posts import add_post_urls, get_post, normalize_share_url
from linkedin.navigation.enums import PostState
from linkedin.sessions.registry import get_session

logger = logging.getLogger(__name__)


def _find_post_url_column(df: pd.DataFrame) -> str:
    possible_cols = ["url", "share_url", "post_url"]
    url_column = next(
        (col for col in df.columns if col.lower() in [c.lower() for c in possible_cols]),
        None,
    )
    if url_column is None:
        raise ValueError(f"No URL column found. Available: {list(df.columns)}")
    return url_column


def load_posts_df(csv_path: Path | str):
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    df = pd.read_csv(csv_path)
    url_column = _find_post_url_column(df)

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


def archive_completed_posts_from_input_csv(
    session: "AccountSession",
    csv_path: Path | str,
    run_id: Optional[str] = None,
) -> Optional[Path]:
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    source_df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    if source_df.empty:
        logger.info("Input CSV is empty, nothing to archive")
        return None

    url_column = _find_post_url_column(source_df)
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    current_run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    completed_rows: list[dict] = []
    remaining_rows: list[dict] = []

    for row in source_df.to_dict(orient="records"):
        raw_url = str(row.get(url_column, "")).strip()
        if not raw_url:
            remaining_rows.append(row)
            continue

        try:
            share_url = normalize_share_url(raw_url)
        except ValueError:
            remaining_rows.append(row)
            continue

        post = get_post(session, share_url)
        if post and post.state == PostState.COMPLETED.value:
            archived_row = dict(row)
            archived_row["share_url"] = share_url
            archived_row["final_state"] = post.state
            archived_row["processed_at"] = now_iso
            archived_row["run_id"] = current_run_id
            completed_rows.append(archived_row)
        else:
            remaining_rows.append(row)

    if not completed_rows:
        logger.info("No completed posts found for archival")
        return None

    archive_dir = csv_path.parent / "processed_runs"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"completed-posts-{current_run_id}.csv"

    pd.DataFrame(completed_rows).to_csv(archive_path, index=False)
    pd.DataFrame(remaining_rows, columns=source_df.columns).to_csv(csv_path, index=False)

    logger.info(
        "Archived %d completed post(s) to %s and kept %d queued post(s) in %s",
        len(completed_rows),
        archive_path,
        len(remaining_rows),
        csv_path,
    )
    return archive_path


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
    archive_completed_posts_from_input_csv(session=session, csv_path=input_csv)
