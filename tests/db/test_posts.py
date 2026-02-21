import pytest

from linkedin.db.models import Post
from linkedin.db.posts import (
    add_posts,
    add_post_urls,
    extract_activity_urn,
    get_post,
    normalize_share_url,
    set_post_state,
)
from linkedin.navigation.enums import PostState


class TestNormalizeShareUrl:
    def test_strips_query_string(self):
        url = "https://www.linkedin.com/posts/a-activity-1?utm_source=x"
        assert normalize_share_url(url) == "https://www.linkedin.com/posts/a-activity-1"

    def test_adds_https_for_scheme_less_url(self):
        url = "www.linkedin.com/posts/a-activity-1"
        assert normalize_share_url(url) == "https://www.linkedin.com/posts/a-activity-1"

    def test_rejects_non_linkedin_url(self):
        with pytest.raises(ValueError, match="Not a LinkedIn URL"):
            normalize_share_url("https://example.com/foo")


class TestExtractActivityUrn:
    def test_extracts_activity_urn_when_present(self):
        url = "https://www.linkedin.com/feed/update/urn:li:activity:7422990665820590081/"
        assert extract_activity_urn(url) == "urn:li:activity:7422990665820590081"

    def test_returns_none_when_missing(self):
        assert extract_activity_urn("https://www.linkedin.com/posts/a-activity-1") is None


class TestAddPostUrls:
    def test_ignores_duplicates_after_normalization(self, fake_session):
        add_post_urls(
            fake_session,
            [
                "https://www.linkedin.com/posts/a-activity-1?utm_source=x",
                "https://www.linkedin.com/posts/a-activity-1?utm_source=y",
            ],
        )
        assert fake_session.db_session.query(Post).count() == 1


class TestAddPosts:
    def test_duplicate_url_prefers_like_and_reshare(self, fake_session):
        add_posts(
            fake_session,
            [
                {
                    "share_url": "https://www.linkedin.com/posts/a-activity-1",
                    "signal_group": "group_like_only",
                    "post_action": "like_only",
                },
                {
                    "share_url": "https://www.linkedin.com/posts/a-activity-1",
                    "signal_group": "group_reshare",
                    "post_action": "like_and_reshare",
                },
            ],
        )
        row = get_post(fake_session, "https://www.linkedin.com/posts/a-activity-1")
        assert row is not None
        assert row.post_action == "like_and_reshare"

    def test_add_post_urls_defaults_to_like_and_reshare(self, fake_session):
        add_post_urls(fake_session, ["https://www.linkedin.com/posts/a-activity-1"])
        row = get_post(fake_session, "https://www.linkedin.com/posts/a-activity-1")
        assert row is not None
        assert row.post_action == "like_and_reshare"

    def test_upgrade_action_reopens_completed_post_for_reshare(self, fake_session):
        share_url = "https://www.linkedin.com/posts/a-activity-1"
        add_posts(fake_session, [{"share_url": share_url, "post_action": "like_only"}])
        set_post_state(fake_session, share_url, PostState.COMPLETED.value)

        add_posts(fake_session, [{"share_url": share_url, "post_action": "like_and_reshare"}])
        row = get_post(fake_session, share_url)
        assert row is not None
        assert row.post_action == "like_and_reshare"
        assert row.state == PostState.LIKED.value


class TestSetPostState:
    def test_creates_post_when_missing(self, fake_session):
        share_url = "https://www.linkedin.com/posts/a-activity-1"
        set_post_state(fake_session, share_url, PostState.DISCOVERED.value)
        row = get_post(fake_session, share_url)
        assert row is not None
        assert row.state == PostState.DISCOVERED.value

    def test_stores_failure_reason_for_failed_posts(self, fake_session):
        share_url = "https://www.linkedin.com/posts/a-activity-1"
        set_post_state(
            fake_session,
            share_url,
            PostState.FAILED.value,
            failure_reason="Like button not found",
        )
        row = get_post(fake_session, share_url)
        assert row is not None
        assert row.state == PostState.FAILED.value
        assert row.failure_reason == "Like button not found"

    def test_clears_failure_reason_when_state_recovers(self, fake_session):
        share_url = "https://www.linkedin.com/posts/a-activity-1"
        set_post_state(
            fake_session,
            share_url,
            PostState.FAILED.value,
            failure_reason="Repost button not found",
        )
        set_post_state(fake_session, share_url, PostState.COMPLETED.value)
        row = get_post(fake_session, share_url)
        assert row is not None
        assert row.state == PostState.COMPLETED.value
        assert row.failure_reason is None
