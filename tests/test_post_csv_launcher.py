import pytest

from linkedin.post_csv_launcher import load_posts_df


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

    def test_no_url_column_raises(self, tmp_path):
        csv = tmp_path / "bad.csv"
        csv.write_text("name\nalice\n")
        with pytest.raises(ValueError, match="No URL column found"):
            load_posts_df(csv)
