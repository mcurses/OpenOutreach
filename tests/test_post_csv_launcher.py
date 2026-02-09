import pytest

from linkedin.db.posts import set_post_state
from linkedin.navigation.enums import PostState
from linkedin.post_csv_launcher import (
    archive_completed_posts_from_input_csv,
    load_posts_df,
)


class TestLoadPostsDf:
    def test_loads_share_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("share_url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        df = load_posts_df(csv)
        assert len(df) == 1
        assert "share_url" in df.columns

    def test_recognizes_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        df = load_posts_df(csv)
        assert len(df) == 1

    def test_recognizes_post_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("post_url\nhttps://www.linkedin.com/posts/a-activity-1\n")
        df = load_posts_df(csv)
        assert len(df) == 1

    def test_recognizes_case_insensitive_url_column(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text("URL\nhttps://www.linkedin.com/posts/a-activity-1\n")
        df = load_posts_df(csv)
        assert len(df) == 1

    def test_deduplicates_exact_duplicates(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
        )
        df = load_posts_df(csv)
        assert len(df) == 1

    def test_deduplicates_after_normalization(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1?utm_source=x\n"
            "https://www.linkedin.com/posts/a-activity-1?utm_source=y\n"
        )
        df = load_posts_df(csv)
        assert len(df) == 1
        assert df.iloc[0]["share_url"] == "https://www.linkedin.com/posts/a-activity-1"

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_posts_df(tmp_path / "missing.csv")

    def test_skips_invalid_urls_and_keeps_valid_ones(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "url,source,timestamp\n"
            "https://www.linkedin.com/posts/a-activity-1,signal,2026-02-08T10:00:00Z\n"
            "https://example.com/not-linkedin,signal,2026-02-08T10:01:00Z\n"
        )
        df = load_posts_df(csv)
        assert len(df) == 1
        assert df.iloc[0]["share_url"] == "https://www.linkedin.com/posts/a-activity-1"

    def test_handles_mixed_row_width_csv(self, tmp_path):
        csv = tmp_path / "posts.csv"
        csv.write_text(
            "share_url\n"
            "https://www.linkedin.com/posts/a-activity-1\n"
            "https://www.linkedin.com/posts/b-activity-2,signal,2026-02-08T10:01:00Z,msg-1,group-1\n"
        )
        df = load_posts_df(csv)
        assert len(df) == 2
        assert "https://www.linkedin.com/posts/a-activity-1" in set(df["share_url"].tolist())
        assert "https://www.linkedin.com/posts/b-activity-2" in set(df["share_url"].tolist())

    def test_no_url_column_raises(self, tmp_path):
        csv = tmp_path / "bad.csv"
        csv.write_text("name\nalice\n")
        with pytest.raises(ValueError, match="No URL column found"):
            load_posts_df(csv)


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
