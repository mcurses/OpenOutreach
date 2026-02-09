# linkedin/post_csv_launcher.py
import logging
import csv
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

def _extract_raw_urls_loose(csv_path: Path) -> list[str]:
    rows: list[list[str]] = []
    with csv_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if not row:
                continue
            if not any(str(cell).strip() for cell in row):
                continue
            rows.append([str(cell).strip() for cell in row])

    if not rows:
        return []

    possible_cols = {"url", "share_url", "post_url"}
    header = rows[0]
    is_header = any(cell.lower() in possible_cols for cell in header)

    if is_header:
        url_idx = next((idx for idx, col in enumerate(header) if col.lower() in possible_cols), 0)
        data_rows = rows[1:]
    else:
        first_value = str(header[0]).strip().lower() if header else ""
        if first_value and "http" not in first_value and "linkedin.com" not in first_value:
            raise ValueError(f"No URL column found. Available: {header}")
        url_idx = 0
        data_rows = rows

    urls = []
    for row in data_rows:
        if url_idx >= len(row):
            continue
        value = str(row[url_idx]).strip()
        if value:
            urls.append(value)
    return urls


def load_posts_df(csv_path: Path | str):
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    urls_df = pd.DataFrame({"raw_url": _extract_raw_urls_loose(csv_path)}).drop_duplicates()

    normalized_urls = []
    invalid_count = 0
    for raw_url in urls_df["raw_url"].tolist():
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

    raw_urls = _extract_raw_urls_loose(csv_path)
    if not raw_urls:
        logger.info("Input CSV is empty, nothing to archive")
        return None

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    current_run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    completed_rows: list[dict] = []
    remaining_urls: list[str] = []

    for raw_url in raw_urls:
        if not raw_url:
            continue

        try:
            share_url = normalize_share_url(raw_url)
        except ValueError:
            remaining_urls.append(raw_url)
            continue

        post = get_post(session, share_url)
        if post and post.state == PostState.COMPLETED.value:
            completed_rows.append({
                "url": raw_url,
                "share_url": share_url,
                "final_state": post.state,
                "processed_at": now_iso,
                "run_id": current_run_id,
            })
        else:
            remaining_urls.append(raw_url)

    if not completed_rows:
        logger.info("No completed posts found for archival")
        return None

    archive_dir = csv_path.parent / "processed_runs"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"completed-posts-{current_run_id}.csv"

    pd.DataFrame(completed_rows).to_csv(archive_path, index=False)
    pd.DataFrame({"url": remaining_urls}).to_csv(csv_path, index=False)

    logger.info(
        "Archived %d completed post(s) to %s and kept %d queued post(s) in %s",
        len(completed_rows),
        archive_path,
        len(remaining_urls),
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
