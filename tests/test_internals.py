"""Config warnings and the AI-action plumbing, with the OpenAI client faked."""

import json
from types import SimpleNamespace

import pytest

from app import ai_actions
from app.config import _bool, configuration_warnings, get_settings


# --- config -------------------------------------------------------------------

def test_bool_parsing(monkeypatch):
    for raw, expected in [
        ("1", True), ("true", True), ("YES", True), (" on ", True),
        ("0", False), ("false", False), ("no", False), ("anything", False),
    ]:
        monkeypatch.setenv("TEST_FLAG", raw)
        assert _bool("TEST_FLAG", not expected) is expected
    monkeypatch.delenv("TEST_FLAG")
    assert _bool("TEST_FLAG", True) is True
    assert _bool("TEST_FLAG", False) is False


def test_no_warnings_for_sane_local_config():
    # conftest pins localhost + a non-default secret.
    assert configuration_warnings() == []


def test_warns_when_rp_id_is_an_ip(monkeypatch):
    monkeypatch.setattr(get_settings(), "rp_id", "192.168.1.10", raising=False)
    warnings = " ".join(configuration_warnings())
    assert "IP address" in warnings


def test_warns_on_non_https_origin_for_real_host(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rp_id", "recall.example.com", raising=False)
    monkeypatch.setattr(settings, "origin", "http://recall.example.com", raising=False)
    warnings = " ".join(configuration_warnings())
    assert "not https" in warnings


def test_warns_on_default_secret_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "secret_key", "change-me", raising=False)
    warnings = " ".join(configuration_warnings())
    assert "SECRET_KEY" in warnings


def test_warns_when_rp_id_does_not_match_origin(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rp_id", "recall.example.com", raising=False)
    monkeypatch.setattr(settings, "origin", "https://recall.other.net", raising=False)
    warnings = " ".join(configuration_warnings())
    assert "did not match the origin" in warnings


def test_no_mismatch_warning_when_rp_id_is_a_parent_of_origin(monkeypatch):
    # A parent domain is a valid RP_ID for a subdomain origin.
    settings = get_settings()
    monkeypatch.setattr(settings, "rp_id", "example.com", raising=False)
    monkeypatch.setattr(settings, "origin", "https://recall.example.com", raising=False)
    warnings = " ".join(configuration_warnings())
    assert "did not match the origin" not in warnings


# --- ai_actions ----------------------------------------------------------------

def _fake_client(reply: str):
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=reply))]
    )
    completions = SimpleNamespace(create=lambda **kw: response)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def test_client_requires_api_key():
    with pytest.raises(RuntimeError, match="OpenAI is not configured"):
        ai_actions._client()


def test_run_parses_title_and_body(monkeypatch):
    reply = json.dumps({"title": "  My Notes ", "body": " - point one\n- point two "})
    monkeypatch.setattr(ai_actions, "_client", lambda: _fake_client(reply))
    title, body = ai_actions._run("instruction", "transcript")
    assert title == "My Notes"
    assert body == "- point one\n- point two"


def test_run_defaults_when_model_omits_fields(monkeypatch):
    monkeypatch.setattr(ai_actions, "_client", lambda: _fake_client("{}"))
    title, body = ai_actions._run("instruction", "transcript")
    assert title == "Untitled"
    assert body == ""


def test_every_action_goes_through_run(monkeypatch):
    seen = []

    def record(instruction, transcript):
        seen.append(transcript)
        return "T", "B"

    monkeypatch.setattr(ai_actions, "_run", record)
    assert set(ai_actions.ACTIONS) == {"notes", "todo", "email"}
    for action in ai_actions.ACTIONS.values():
        assert action("dictated words") == ("T", "B")
    assert seen == ["dictated words"] * 3
