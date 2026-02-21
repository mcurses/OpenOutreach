import pytest

from linkedin.actions import post as post_actions
from linkedin.navigation.exceptions import SkipProfile


class _DummyButton:
    def __init__(self):
        self.clicks = 0

    def click(self):
        self.clicks += 1


class _DummySession:
    class _Page:
        pass

    page = _Page()
    page.keyboard = type(
        "KeyboardStub",
        (),
        {"press": staticmethod(lambda _key: None)},
    )()

    @staticmethod
    def wait(to_scrape=False):
        return None


def test_ensure_reshare_requires_confirmed_state(monkeypatch):
    session = _DummySession()
    btn = _DummyButton()

    monkeypatch.setattr(post_actions, "_all_visible_matching", lambda _p, _s: [btn])
    monkeypatch.setattr(post_actions, "_looks_like_repost_action_button", lambda _l: True)
    monkeypatch.setattr(post_actions, "_is_reshared", lambda _s: False)
    monkeypatch.setattr(post_actions, "_menu_shows_undo_repost", lambda _s: False)
    monkeypatch.setattr(post_actions, "_repost_menu_visible", lambda _s: True)
    monkeypatch.setattr(post_actions, "_click_repost_menu_action", lambda _s: True)
    monkeypatch.setattr(post_actions, "_click_reshare_confirm_if_present", lambda _s: False)
    monkeypatch.setattr(post_actions, "_verify_reshare_state", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_already_reshared_toast", lambda _s, timeout_s=0.0: False)
    monkeypatch.setattr(post_actions, "_reshare_dialog_indicator_visible", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_reshare_success_toast", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_reshare_error_toast", lambda _s: False)
    monkeypatch.setattr(post_actions, "_close_active_overlay", lambda _s: None)

    with pytest.raises(SkipProfile, match="Repost action not completed"):
        post_actions.ensure_reshare(session)
    assert btn.clicks == 1


def test_ensure_reshare_retries_after_non_menu_overlay(monkeypatch):
    session = _DummySession()
    btn_a = _DummyButton()
    btn_b = _DummyButton()
    buttons = [btn_a, btn_b]

    monkeypatch.setattr(post_actions, "_all_visible_matching", lambda _p, _s: buttons)
    monkeypatch.setattr(post_actions, "_looks_like_repost_action_button", lambda _l: True)
    monkeypatch.setattr(post_actions, "_is_reshared", lambda _s: False)
    monkeypatch.setattr(post_actions, "_menu_shows_undo_repost", lambda _s: False)

    menu_visible_calls = iter([False, True])
    monkeypatch.setattr(post_actions, "_repost_menu_visible", lambda _s: next(menu_visible_calls))
    monkeypatch.setattr(post_actions, "_click_repost_menu_action", lambda _s: True)
    monkeypatch.setattr(post_actions, "_click_reshare_confirm_if_present", lambda _s: False)
    monkeypatch.setattr(post_actions, "_verify_reshare_state", lambda _s: True)
    monkeypatch.setattr(post_actions, "_has_already_reshared_toast", lambda _s, timeout_s=0.0: False)
    monkeypatch.setattr(post_actions, "_reshare_dialog_indicator_visible", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_reshare_success_toast", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_reshare_error_toast", lambda _s: False)
    monkeypatch.setattr(post_actions, "_close_active_overlay", lambda _s: None)

    result = post_actions.ensure_reshare(session)
    assert result is True
    assert btn_a.clicks == 1
    assert btn_b.clicks == 1


def test_ensure_reshare_detects_already_reshared(monkeypatch):
    session = _DummySession()
    btn = _DummyButton()

    monkeypatch.setattr(post_actions, "_all_visible_matching", lambda _p, _s: [btn])
    monkeypatch.setattr(post_actions, "_is_reshared", lambda _s: True)

    result = post_actions.ensure_reshare(session)
    assert result is False
    assert btn.clicks == 0


def test_verify_reshare_state_accepts_reshared_dialog(monkeypatch):
    session = _DummySession()
    monkeypatch.setattr(post_actions, "_is_reshared", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_already_reshared_toast", lambda _s, timeout_s=0.0: False)
    monkeypatch.setattr(post_actions, "_reshare_dialog_indicator_visible", lambda _s: True)
    monkeypatch.setattr(post_actions, "_close_active_overlay", lambda _s: None)

    assert post_actions._verify_reshare_state(session, timeout_s=0.2) is True


def test_verify_reshare_state_accepts_already_reshared_toast(monkeypatch):
    session = _DummySession()
    monkeypatch.setattr(post_actions, "_is_reshared", lambda _s: False)
    monkeypatch.setattr(post_actions, "_has_already_reshared_toast", lambda _s, timeout_s=0.0: True)
    monkeypatch.setattr(post_actions, "_reshare_dialog_indicator_visible", lambda _s: False)
    monkeypatch.setattr(post_actions, "_close_active_overlay", lambda _s: None)

    assert post_actions._verify_reshare_state(session, timeout_s=0.2) is True
