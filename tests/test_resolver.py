"""Tests for configuration resolver."""

from paude.config.resolver import resolve_create_options
from paude.config.user_config import SessionDefaults, UserDefaults


def _resolve(**kw):
    """Helper to call resolve_create_options with sensible defaults."""
    base = {
        "cli_backend": None,
        "cli_agent": None,
        "cli_provider": None,
        "cli_yolo": None,
        "cli_git": None,
        "cli_pvc_size": None,
        "cli_platform": None,
        "cli_openshift_context": None,
        "cli_openshift_namespace": None,
        "cli_gpu": None,
        "cli_allowed_domains": None,
        "cli_otel_endpoint": None,
        "cli_claude_oauth": None,
        "cli_cache": None,
        "cli_sync_config": None,
        "cli_nested": None,
        "cli_live": None,
        "cli_read_only": None,
        "cli_cloud_creds": None,
        "project_config": None,
        "user_defaults": UserDefaults(),
    }
    base.update(kw)
    return resolve_create_options(**base)


def test_session_toggle_builtin_default_false():
    """Session toggles default to False with built-in source."""
    r = _resolve()
    assert r.claude_oauth.value is False
    assert r.claude_oauth.source == "built-in"
    assert r.cache.value is False
    assert r.cache.source == "built-in"


def test_session_toggle_config_default():
    """Session toggles resolve from user defaults when set."""
    ud = UserDefaults(session=SessionDefaults(cache=True, claude_oauth=True))
    r = _resolve(user_defaults=ud)
    assert r.cache.value is True
    assert r.cache.source == "user defaults"
    assert r.claude_oauth.value is True
    assert r.claude_oauth.source == "user defaults"


def test_cli_overrides_config_off():
    """CLI flags override user defaults."""
    ud = UserDefaults(session=SessionDefaults(cache=True))
    r = _resolve(user_defaults=ud, cli_cache=False)
    assert r.cache.value is False
    assert r.cache.source == "cli"
