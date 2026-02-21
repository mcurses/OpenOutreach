import pytest

from linkedin.db.posts import set_post_state
from linkedin.navigation.enums import PostState
from linkedin.post_csv_launcher import (
    archive_completed_posts_from_input_csv,
    load_posts_df,
    process_bridge_events,
)


class TestLoadPostsDf:
    def test_loads_share_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("share_url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert "share_url" in df.columns

    def test_recognizes_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1

    def test_recognizes_post_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("post_url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1

    def test_recognizes_case_insensitive_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("URL\nhttps://www.linkedin.com/posts/a-activity-1\n")
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1

    def test_deduplicates_exact_duplicates(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
        )
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1

    def test_deduplicates_after_normalization(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1?utm_source=x\n"
            "https://www.linkedin.com/posts/a-activity-1?utm_source=y\n"
        )
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert df.iloc[0]["share_url"] == "https://www.linkedin.com/posts/a-activity-1"

    def test_missing_file_raises(self, tmp_path):
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        with pytest.raises(FileNotFoundError):
            load_posts_df(tmp_path / "missing.csv", session=Session())

    def test_skips_invalid_urls_and_keeps_valid_ones(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,source,timestamp\n"
            "https://www.linkedin.com/posts/a-activity-1,signal,2026-02-08T10:00:00Z\n"
            "https://example.com/not-linkedin,signal,2026-02-08T10:01:00Z\n"
        )
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert df.iloc[0]["share_url"] == "https://www.linkedin.com/posts/a-activity-1"

    def test_handles_mixed_row_width_csv(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
            "https://www.linkedin.com/posts/b-activity-2,signal,2026-02-08T10:01:00Z,msg-1,group-1\n"
        )
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        df = load_posts_df(csv, session=Session())
        assert len(df) == 2
        assert "https://www.linkedin.com/posts/a-activity-1" in set(df["share_url"].tolist())
        assert "https://www.linkedin.com/posts/b-activity-2" in set(df["share_url"].tolist())

    def test_no_url_column_raises(self, tmp_path):
        csv = tmp_path / "bad.csv"
        csv.write_text("name\nalice\n")
        class Session:
            account_cfg = {"reshare_enabled_signal_groups": [], "default_post_action": "like_and_reshare"}
        with pytest.raises(ValueError, match="No URL column found"):
            load_posts_df(csv, session=Session())

    def test_signal_group_policy_reshares_only_allowed_groups(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,signal_group\n"
            "https://www.linkedin.com/posts/a-activity-1,always_reshare\n"
            "https://www.linkedin.com/posts/b-activity-2,like_only_group\n"
        )

        class Session:
            account_cfg = {
                "reshare_enabled_signal_groups": ["always_reshare"],
                "default_post_action": "like_only",
            }

        df = load_posts_df(csv, session=Session())
        rows = {r["share_url"]: r for r in df.to_dict(orient="records")}
        assert rows["https://www.linkedin.com/posts/a-activity-1"]["post_action"] == "like_and_reshare"
        assert rows["https://www.linkedin.com/posts/b-activity-2"]["post_action"] == "like_only"

    def test_duplicate_url_prefers_like_and_reshare(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,signal_group\n"
            "https://www.linkedin.com/posts/a-activity-1,low_priority\n"
            "https://www.linkedin.com/posts/a-activity-1,always_reshare\n"
        )

        class Session:
            account_cfg = {
                "reshare_enabled_signal_groups": ["always_reshare"],
                "default_post_action": "like_only",
            }

        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert df.iloc[0]["post_action"] == "like_and_reshare"

    def test_reads_group_id_column_from_listener_csv(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,source,timestamp,signal_message_id,group_id\n"
            "https://www.linkedin.com/posts/a-activity-1,signal-listener,2026-02-13T12:00:00Z,msg-1,w1fILx3+btT09d9ar63mtFRAd2yoWrerMihxJQIGg7U=\n"
        )

        class Session:
            account_cfg = {
                "reshare_enabled_signal_groups": ["w1fILx3+btT09d9ar63mtFRAd2yoWrerMihxJQIGg7U=".lower()],
                "default_post_action": "like_only",
            }

        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert df.iloc[0]["signal_group"] == "w1filx3+btt09d9ar63mtfrad2yowrermihxjqigg7u="
        assert df.iloc[0]["post_action"] == "like_and_reshare"

    def test_fallback_extracts_group_id_for_mixed_legacy_rows(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,signal_group\n"
            "https://www.linkedin.com/posts/a-activity-1,signal-listener,2026-02-13T12:00:00Z,msg-1,NiX6h07x8IylujZBeqFMVTX3da0MuvX1qm1vpK5de84=\n"
        )

        class Session:
            account_cfg = {
                "reshare_enabled_signal_groups": ["nix6h07x8iylujzbeqfmvtx3da0muvx1qm1vpk5de84="],
                "default_post_action": "like_only",
            }

        df = load_posts_df(csv, session=Session())
        assert len(df) == 1
        assert df.iloc[0]["signal_group"] == "nix6h07x8iylujzbeqfmvtx3da0muvx1qm1vpk5de84="
        assert df.iloc[0]["post_action"] == "like_and_reshare"


def test_archives_completed_posts_and_rewrites_queue(fake_session, tmp_path):
    csv = tmp_path / "posts.csv"
    csv.write_text(
        "url,source\n"
        "https://www.linkedin.com/posts/a-activity-1,signal\n"
        "https://www.linkedin.com/posts/b-activity-2,signal\n"
    )

    set_post_state(fake_session, "https://www.linkedin.com/posts/a-activity-1", PostState.COMPLETED.value)
    set_post_state(fake_session, "https://www.linkedin.com/posts/b-activity-2", PostState.LIKED.value)

    archive_path = archive_completed_posts_from_input_csv(
        session=fake_session,
        csv_path=csv,
        run_id="testrun",
    )

    assert archive_path is not None
    assert archive_path.name == "completed-posts-testrun.csv"
    assert archive_path.parent.name == "processed_runs"

    archived = archive_path.read_text()
    assert "a-activity-1" in archived
    assert "completed" in archived
    assert "testrun" in archived
    assert "b-activity-2" not in archived

    queue_after = csv.read_text()
    assert "b-activity-2" in queue_after
    assert "a-activity-1" not in queue_after


def test_archive_no_completed_posts_keeps_queue(fake_session, tmp_path):
    csv = tmp_path / "posts.csv"
    csv.write_text("url\nhttps://www.linkedin.com/posts/a-activity-1\n")
    set_post_state(fake_session, "https://www.linkedin.com/posts/a-activity-1", PostState.LIKED.value)

    archive_path = archive_completed_posts_from_input_csv(session=fake_session, csv_path=csv, run_id="testrun")

    assert archive_path is None
    assert csv.exists()
    assert "a-activity-1" in csv.read_text()


def test_process_bridge_events_emits_completed_outcome(fake_session, tmp_path, monkeypatch):
    ingress = tmp_path / "events.jsonl"
    egress = tmp_path / "outcomes.jsonl"
    ingress.write_text(
        '{"contract_version":1,"type":"bridge.event.v1","event_id":"evt1","url":"https://www.linkedin.com/posts/a-activity-1","url_normalized":"https://www.linkedin.com/posts/a-activity-1","requested_action":"like_and_reshare","source":"signal","created_at":"2026-02-21T12:00:00Z","group_id":"g","signal_message_id":"m1"}\n'
    )

    def _fake_process_posts(session, posts):
        for post in posts:
            set_post_state(session, post["share_url"], PostState.COMPLETED.value)

    monkeypatch.setattr("linkedin.post_csv_launcher.process_posts", _fake_process_posts)
    process_bridge_events(
        session=fake_session,
        input_path=ingress,
        output_path=egress,
        handle="jane_doe_main",
    )

    lines = [line for line in egress.read_text().splitlines() if line.strip()]
    assert len(lines) == 1
    assert '"event_id": "evt1"' in lines[0]
    assert '"state": "completed"' in lines[0]


def test_process_bridge_events_skips_events_with_existing_outcome(fake_session, tmp_path, monkeypatch):
    ingress = tmp_path / "events.jsonl"
    egress = tmp_path / "outcomes.jsonl"
    ingress.write_text(
        '{"contract_version":1,"type":"bridge.event.v1","event_id":"evt1","url":"https://www.linkedin.com/posts/a-activity-1","url_normalized":"https://www.linkedin.com/posts/a-activity-1","requested_action":"like_and_reshare","source":"signal","created_at":"2026-02-21T12:00:00Z"}\n'
    )
    egress.write_text(
        '{"contract_version":1,"type":"bridge.outcome.v1","event_id":"evt1","url_normalized":"https://www.linkedin.com/posts/a-activity-1","state":"completed","processed_at":"2026-02-21T12:01:00Z","run_id":"x","worker":{"repo":"OpenOutreach","campaign":"like_reshare","handle":"jane"}}\n'
    )

    def _unexpected_call(_session, _posts):
        raise AssertionError("process_posts should not run for already completed event")

    monkeypatch.setattr("linkedin.post_csv_launcher.process_posts", _unexpected_call)
    process_bridge_events(
        session=fake_session,
        input_path=ingress,
        output_path=egress,
        handle="jane_doe_main",
    )

    lines = [line for line in egress.read_text().splitlines() if line.strip()]
    assert len(lines) == 1
