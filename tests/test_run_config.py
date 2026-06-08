"""Tests for the run_config composer (live + nested mode flag composition)."""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.podman.exceptions import (
    LiveModeUnsupportedError,
    NestedModeUnsupportedError,
)
from paude.backends.podman.nested import build_nested_run_flags

WORKSPACE = Path("/ws")
UID = 1000
GID = 1000


def _build(**overrides):
    """Call build_run_config with sensible defaults; caller may override."""
    from paude.backends.podman.run_config import build_run_config

    defaults = {
        "live": False,
        "live_mask": [],
        "nested": False,
        "workspace": WORKSPACE,
        "uid": UID,
        "gid": GID,
        "engine_binary": "podman",
        "linux": True,
    }
    defaults.update(overrides)
    return build_run_config(**defaults)


# ---------------------------------------------------------------------------
# Neither flag set
# ---------------------------------------------------------------------------


def test_neither_returns_empty_run_config():
    cfg = _build()
    assert cfg.mounts == []
    assert cfg.userns is None
    assert cfg.user is None
    assert cfg.run_flags == []


# ---------------------------------------------------------------------------
# Live only
# ---------------------------------------------------------------------------


def test_live_only_mounts_workspace():
    cfg = _build(live=True)
    # The workspace bind mount must appear
    assert f"{WORKSPACE}:/pvc/workspace:z" in " ".join(cfg.mounts)


def test_live_only_userns():
    cfg = _build(live=True)
    assert cfg.userns == "keep-id:uid=1000,gid=1000"


def test_live_only_user():
    cfg = _build(live=True)
    assert cfg.user == "1000:0"


def test_live_only_run_flags_empty():
    cfg = _build(live=True)
    assert cfg.run_flags == []


# ---------------------------------------------------------------------------
# Nested only
# ---------------------------------------------------------------------------


def test_nested_only_mounts_empty():
    cfg = _build(nested=True)
    assert cfg.mounts == []


def test_nested_only_userns_has_size():
    cfg = _build(nested=True)
    assert cfg.userns == "keep-id:uid=1000,gid=1000,size=65536"


def test_nested_only_user():
    cfg = _build(nested=True)
    assert cfg.user == "1000:0"


def test_nested_only_run_flags():
    cfg = _build(nested=True)
    assert cfg.run_flags == build_nested_run_flags()


# ---------------------------------------------------------------------------
# Both flags set
# ---------------------------------------------------------------------------


def test_both_live_mounts_present():
    cfg = _build(live=True, nested=True)
    assert f"{WORKSPACE}:/pvc/workspace:z" in " ".join(cfg.mounts)


def test_both_userns_has_size_65536():
    """Nested userns (size=65536) supersedes live's userns."""
    cfg = _build(live=True, nested=True)
    assert "size=65536" in cfg.userns


def test_both_run_flags_equal_nested_flags():
    cfg = _build(live=True, nested=True)
    assert cfg.run_flags == build_nested_run_flags()


def test_both_user():
    cfg = _build(live=True, nested=True)
    assert cfg.user == "1000:0"


# ---------------------------------------------------------------------------
# Precondition failures
# ---------------------------------------------------------------------------


def test_live_on_docker_raises():
    with pytest.raises(LiveModeUnsupportedError):
        _build(live=True, engine_binary="docker")


def test_nested_on_docker_raises():
    with pytest.raises(NestedModeUnsupportedError):
        _build(nested=True, engine_binary="docker")
