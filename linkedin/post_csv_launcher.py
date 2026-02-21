# linkedin/post_csv_launcher.py
import logging
import csv
import re
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from linkedin.campaigns.like_reshare import process_posts
from linkedin.conf import get_first_active_account
from linkedin.db.posts import add_posts, get_post, normalize_share_url, normalize_signal_group
from linkedin.navigation.enums import PostAction, PostState
from linkedin.sessions.registry import get_session

logger = logging.getLogger(__name__)

URL_COLUMN_NAMES = {"url", "share_url", "post_url"}
SIGNAL_GROUP_COLUMN_NAMES = {"signal_group", "group", "source_group", "group_id", "groupid"}
GROUP_ID_VALUE_RE = re.compile(r"^[A-Za-z0-9+/=]{16,}$")
BRIDGE_EVENT_TYPE = "bridge.event.v1"
BRIDGE_OUTCOME_TYPE = "bridge.outcome.v1"
BRIDGE_CONTRACT_VERSION = 1


def _looks_like_group_id(value: str | None) -> bool:
    if value is None:
        return False
    candidate = str(value).strip()
    if not candidate:
        return False
    return bool(GROUP_ID_VALUE_RE.match(candidate))


def _extract_fallback_group_id_from_row(row: list[str], url_idx: int) -> str | None:
    # Listener rows may contain extra columns even if header only has "url".
    # Prefer the right-most base64-ish token, excluding the URL column.
    for idx in range(len(row) - 1, -1, -1):
        if idx == url_idx:
            continue
        value = normalize_signal_group(row[idx])
        if _looks_like_group_id(value):
            return value
    return None


def _extract_rows_loose(csv_path: Path) -> list[dict]:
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

    header = rows[0]
    lower_header = [cell.lower() for cell in header]
    is_header = any(cell in URL_COLUMN_NAMES for cell in lower_header)

    if is_header:
        url_idx = next((idx for idx, col in enumerate(lower_header) if col in URL_COLUMN_NAMES), 0)
        signal_idx = next((idx for idx, col in enumerate(lower_header) if col in SIGNAL_GROUP_COLUMN_NAMES), None)
        data_rows = rows[1:]
    else:
        first_value = str(header[0]).strip().lower() if header else ""
        if first_value and "http" not in first_value and "linkedin.com" not in first_value:
            raise ValueError(f"No URL column found. Available: {header}")
        url_idx = 0
        signal_idx = None
        data_rows = rows

    parsed_rows: list[dict] = []
    for row in data_rows:
        if url_idx >= len(row):
            continue
        value = str(row[url_idx]).strip()
        if value:
            signal_group = None
            if signal_idx is not None and signal_idx < len(row):
                signal_group = normalize_signal_group(row[signal_idx])
            if not _looks_like_group_id(signal_group):
                fallback_group_id = _extract_fallback_group_id_from_row(row, url_idx=url_idx)
                if fallback_group_id:
                    signal_group = fallback_group_id
            parsed_rows.append({"raw_url": value, "signal_group": signal_group})
    return parsed_rows


def _read_jsonl_rows(file_path: Path) -> list[dict]:
    if not file_path.exists():
        return []
    rows: list[dict] = []
    with file_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            raw = line.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("Skipping malformed JSONL line in %s", file_path)
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def _append_jsonl_row(file_path: Path, row: dict):
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=True) + "\n")


def _default_event_id(row: dict) -> str:
    digest = hashlib.sha256(
        "|".join(
            [
                str(row.get("url_normalized") or row.get("url") or ""),
                str(row.get("group_id") or ""),
                str(row.get("signal_message_id") or ""),
                str(row.get("created_at") or ""),
                str(row.get("source") or ""),
            ]
        ).encode("utf-8")
    ).hexdigest()
    return digest[:20]


def _load_bridge_events(input_path: Path, session: "AccountSession") -> list[dict]:
    rows = _read_jsonl_rows(input_path)
    if not rows:
        return []

    events: list[dict] = []
    seen_event_ids: set[str] = set()
    for row in rows:
        if row.get("type") != BRIDGE_EVENT_TYPE:
            continue
        event_id = str(row.get("event_id") or _default_event_id(row)).strip()
        if not event_id or event_id in seen_event_ids:
            continue
        seen_event_ids.add(event_id)

        raw_url = str(row.get("url_normalized") or row.get("url") or "").strip()
        try:
            share_url = normalize_share_url(raw_url)
            invalid_reason = None
        except ValueError:
            share_url = ""
            invalid_reason = f"Invalid LinkedIn URL: {raw_url}"

        signal_group = normalize_signal_group(row.get("group_id"))
        requested_action = str(row.get("requested_action") or "").strip().lower()
        if requested_action not in {PostAction.LIKE_ONLY.value, PostAction.LIKE_AND_RESHARE.value}:
            requested_action = resolve_post_action(session, signal_group)

        events.append(
            {
                "event_id": event_id,
                "raw_url": raw_url,
                "share_url": share_url,
                "signal_group": signal_group,
                "post_action": requested_action,
                "source": str(row.get("source") or "").strip(),
                "signal_message_id": str(row.get("signal_message_id") or "").strip(),
                "created_at": str(row.get("created_at") or "").strip(),
                "invalid_reason": invalid_reason,
            }
        )
    return events


def _load_existing_outcome_event_ids(output_path: Path) -> set[str]:
    rows = _read_jsonl_rows(output_path)
    terminal_states = {PostState.COMPLETED.value, PostState.FAILED.value, "completed", "failed", "skipped"}
    event_ids = set()
    for row in rows:
        if row.get("type") != BRIDGE_OUTCOME_TYPE:
            continue
        event_id = str(row.get("event_id") or "").strip()
        if not event_id:
            continue
        state = str(row.get("state") or "").strip().lower()
        if state in terminal_states:
            event_ids.add(event_id)
    return event_ids


def _emit_bridge_outcome(
    output_path: Path,
    *,
    event: dict,
    state: str,
    run_id: str,
    handle: str,
    failure_reason: str | None = None,
):
    row = {
        "contract_version": BRIDGE_CONTRACT_VERSION,
        "type": BRIDGE_OUTCOME_TYPE,
        "event_id": event["event_id"],
        "url_normalized": event.get("share_url") or event.get("raw_url") or "",
        "state": state,
        "processed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "run_id": run_id,
        "requested_action": event.get("post_action") or PostAction.LIKE_AND_RESHARE.value,
        "applied_action": event.get("post_action") or PostAction.LIKE_AND_RESHARE.value,
        "source": event.get("source") or "",
        "group_id": event.get("signal_group") or "",
        "signal_message_id": event.get("signal_message_id") or "",
        "failure_reason": failure_reason or "",
        "evidence_type": "post_state",
        "worker": {
            "repo": "OpenOutreach",
            "campaign": "like_reshare",
            "handle": handle,
        },
    }
    _append_jsonl_row(output_path, row)


def process_bridge_events(
    session: "AccountSession",
    input_path: Path | str,
    output_path: Path | str,
    *,
    handle: str,
):
    ingress_path = Path(input_path)
    egress_path = Path(output_path)
    if not ingress_path.exists():
        logger.info("Bridge ingress file not found, nothing to process: %s", ingress_path)
        return

    events = _load_bridge_events(ingress_path, session=session)
    if not events:
        logger.info("No bridge events found in %s", ingress_path)
        return

    processed_event_ids = _load_existing_outcome_event_ids(egress_path)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    logger.info("Loaded %d bridge events (%d already completed)", len(events), len(processed_event_ids))

    for event in events:
        if event["event_id"] in processed_event_ids:
            continue

        if event["invalid_reason"]:
            _emit_bridge_outcome(
                egress_path,
                event=event,
                state=PostState.FAILED.value,
                run_id=run_id,
                handle=handle,
                failure_reason=event["invalid_reason"],
            )
            continue

        post_payload = {
            "share_url": event["share_url"],
            "signal_group": event["signal_group"],
            "post_action": event["post_action"],
        }
        add_posts(session, [post_payload])
        process_posts(session, [post_payload])
        post_db = get_post(session, event["share_url"])
        if post_db is None:
            final_state = PostState.FAILED.value
            failure_reason = "Post row missing after processing"
        else:
            final_state = str(post_db.state)
            failure_reason = post_db.failure_reason

        if final_state not in {PostState.COMPLETED.value, PostState.FAILED.value}:
            final_state = "skipped"

        _emit_bridge_outcome(
            egress_path,
            event=event,
            state=final_state,
            run_id=run_id,
            handle=handle,
            failure_reason=failure_reason,
        )

def resolve_post_action(session: "AccountSession", signal_group: str | None) -> str:
    cfg = session.account_cfg
    default_action = str(cfg.get("default_post_action", PostAction.LIKE_AND_RESHARE.value)).strip().lower()
    if default_action not in {PostAction.LIKE_ONLY.value, PostAction.LIKE_AND_RESHARE.value}:
        default_action = PostAction.LIKE_AND_RESHARE.value

    allowed_groups = set(cfg.get("reshare_enabled_signal_groups", []) or [])
    if not allowed_groups:
        return default_action
    if signal_group and signal_group in allowed_groups:
        return PostAction.LIKE_AND_RESHARE.value
    return PostAction.LIKE_ONLY.value


def load_posts_df(csv_path: Path | str, session: "AccountSession"):
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    parsed_rows = _extract_rows_loose(csv_path)
    rows_df = pd.DataFrame(parsed_rows)
    if rows_df.empty:
        rows_df = pd.DataFrame(columns=["raw_url", "signal_group"])
    rows_df = rows_df.drop_duplicates()

    normalized_rows = []
    invalid_count = 0
    for row in rows_df.to_dict(orient="records"):
        raw_url = row["raw_url"]
        try:
            share_url = normalize_share_url(raw_url)
        except ValueError:
            invalid_count += 1
            logger.warning("Skipping invalid post URL: %s", raw_url)
            continue
        signal_group = normalize_signal_group(row.get("signal_group"))
        normalized_rows.append(
            {
                "share_url": share_url,
                "signal_group": signal_group,
                "post_action": resolve_post_action(session, signal_group),
            }
        )

    if not normalized_rows:
        posts_df = pd.DataFrame(columns=["share_url", "signal_group", "post_action"])
    else:
        posts_df = pd.DataFrame(normalized_rows)
        # Duplicate URL policy: keep strongest action (like_and_reshare beats like_only)
        action_order = pd.Categorical(
            posts_df["post_action"],
            categories=[PostAction.LIKE_ONLY.value, PostAction.LIKE_AND_RESHARE.value],
            ordered=True,
        )
        posts_df = (
            posts_df.assign(_action_rank=action_order)
            .sort_values("_action_rank", ascending=False)
            .drop_duplicates(subset=["share_url"], keep="first")
            .drop(columns=["_action_rank"])
        )

    dropped = len(rows_df) - len(posts_df) - invalid_count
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

    raw_rows = _extract_rows_loose(csv_path)
    if not raw_rows:
        logger.info("Input CSV is empty, nothing to archive")
        return None

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    current_run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    completed_rows: list[dict] = []
    remaining_rows: list[dict] = []

    for row in raw_rows:
        raw_url = row["raw_url"]
        if not raw_url:
            continue

        try:
            share_url = normalize_share_url(raw_url)
        except ValueError:
            remaining_rows.append(row)
            continue

        post = get_post(session, share_url)
        if post and post.state == PostState.COMPLETED.value:
            completed_rows.append({
                "url": raw_url,
                "share_url": share_url,
                "signal_group": row.get("signal_group"),
                "final_state": post.state,
                "processed_at": now_iso,
                "run_id": current_run_id,
            })
        else:
            remaining_rows.append(row)

    if not completed_rows:
        logger.info("No completed posts found for archival")
        return None

    archive_dir = csv_path.parent / "processed_runs"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"completed-posts-{current_run_id}.csv"

    pd.DataFrame(completed_rows).to_csv(archive_path, index=False)
    remaining_df = pd.DataFrame(remaining_rows, columns=["raw_url", "signal_group"]).rename(columns={"raw_url": "url"})
    remaining_df.to_csv(csv_path, index=False)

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

    logger.info("Launching post campaign -> running as @%s | input: %s", handle, input_csv)
    session.ensure_browser()
    input_path = Path(input_csv)
    if input_path.suffix.lower() == ".jsonl":
        output_jsonl = session.account_cfg.get("post_output_jsonl")
        if not output_jsonl:
            output_jsonl = Path("assets/bridge/egress/outcomes.jsonl")
        logger.info("Bridge mode enabled -> ingress: %s | egress: %s", input_path, output_jsonl)
        process_bridge_events(
            session=session,
            input_path=input_path,
            output_path=output_jsonl,
            handle=handle,
        )
        return

    posts_df = load_posts_df(input_csv, session=session)
    add_posts(session, posts_df.to_dict(orient="records"))
    posts = posts_df.to_dict(orient="records")
    action_counts = posts_df["post_action"].value_counts().to_dict() if not posts_df.empty else {}
    logger.info(
        "Loaded %d posts from CSV - policy: %s",
        len(posts),
        action_counts or {PostAction.LIKE_AND_RESHARE.value: 0, PostAction.LIKE_ONLY.value: 0},
    )
    process_posts(session, posts)
    archive_completed_posts_from_input_csv(session=session, csv_path=input_csv)
