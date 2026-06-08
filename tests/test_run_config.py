"""Tests for the run_config composer (live + nested mode flag composition)."""

from __future__ import annotations

import types
from pathlib import Path

import pytest

import paude.backends.podman.run_config as run_config_module
from paude.backends.podman.exceptions import (
    LiveModeUnsupportedError,
    NestedModeUnsupportedError,
)
from paude.backends.podman.nested import build_nested_run_flags
from paude.backends.podman.run_config import build_run_config, workspace_is_unowned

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
        "session_name": "sess",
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
    assert cfg.mask_plan == []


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


# ---------------------------------------------------------------------------
# workspace_is_unowned
# ---------------------------------------------------------------------------


def test_workspace_is_unowned_false_when_owned(monkeypatch, tmp_path):
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p: types.SimpleNamespace(st_uid=1000)
    )
    assert workspace_is_unowned(tmp_path, uid=1000) is False


def test_workspace_is_unowned_true_when_other_uid(monkeypatch, tmp_path):
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p: types.SimpleNamespace(st_uid=0)
    )
    assert workspace_is_unowned(tmp_path, uid=1000) is True


def test_workspace_is_unowned_force_seam(monkeypatch, tmp_path):
    monkeypatch.setenv("PAUDE_FORCE_UNOWNED_MOUNTS", "1")
    assert workspace_is_unowned(tmp_path, uid=1000) is True


def test_build_run_config_live_unowned_uses_overlay(monkeypatch):
    monkeypatch.setenv("PAUDE_FORCE_UNOWNED_MOUNTS", "1")
    cfg = _build(live=True, engine_binary="podman", linux=True)
    joined = " ".join(cfg.mounts)
    assert f"{WORKSPACE}:/pvc/workspace:O" in joined


def test_build_run_config_live_read_only_uses_ro_z(monkeypatch):
    """live=True, read_only=True on an owned workspace must produce :ro,z."""
    monkeypatch.delenv("PAUDE_FORCE_UNOWNED_MOUNTS", raising=False)
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p, *a, **k: types.SimpleNamespace(st_uid=UID)
    )
    cfg = _build(live=True, read_only=True, engine_binary="podman", linux=True)
    joined = " ".join(cfg.mounts)
    assert f"{WORKSPACE}:/pvc/workspace:ro,z" in joined


# ---------------------------------------------------------------------------
# mount_dirs (multi-directory) path
# ---------------------------------------------------------------------------


def test_mount_dirs_empty_unchanged():
    """mount_dirs empty behaves exactly like the no-mode default."""
    cfg = _build(mount_dirs=[])
    assert cfg.mounts == []
    assert cfg.userns is None
    assert cfg.user is None


def test_mount_dirs_binds_each_dir(monkeypatch):
    """Two host dirs bind under /pvc/workspace/<basename> with :z and set userns/user."""
    monkeypatch.delenv("PAUDE_FORCE_UNOWNED_MOUNTS", raising=False)
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p, *a, **k: types.SimpleNamespace(st_uid=UID)
    )
    cfg = _build(mount_dirs=["/x/a", "/y/b"], engine_binary="podman", linux=True)
    joined = " ".join(cfg.mounts)
    assert "/x/a:/pvc/workspace/a:z" in joined
    assert "/y/b:/pvc/workspace/b:z" in joined
    assert cfg.userns == "keep-id:uid=1000,gid=1000"
    assert cfg.user == "1000:0"


def test_mount_dirs_does_not_bind_workspace(monkeypatch):
    """mount_dirs REPLACES the single-workspace live bind (no cwd bind)."""
    monkeypatch.delenv("PAUDE_FORCE_UNOWNED_MOUNTS", raising=False)
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p, *a, **k: types.SimpleNamespace(st_uid=UID)
    )
    cfg = _build(mount_dirs=["/x/a"], engine_binary="podman", linux=True)
    assert f"{WORKSPACE}:/pvc/workspace:" not in " ".join(cfg.mounts)


def test_mount_dirs_duplicate_basename_raises(monkeypatch):
    monkeypatch.delenv("PAUDE_FORCE_UNOWNED_MOUNTS", raising=False)
    monkeypatch.setattr(
        run_config_module.os, "stat", lambda p, *a, **k: types.SimpleNamespace(st_uid=UID)
    )
    with pytest.raises(ValueError, match="Duplicate mount target"):
        _build(mount_dirs=["/x/src", "/y/src"], engine_binary="podman", linux=True)


def test_mount_dirs_on_docker_raises():
    with pytest.raises(LiveModeUnsupportedError):
        _build(mount_dirs=["/x/a"], engine_binary="docker")


def test_mount_dirs_unowned_uses_overlay(monkeypatch):
    monkeypatch.setenv("PAUDE_FORCE_UNOWNED_MOUNTS", "1")
    cfg = _build(mount_dirs=["/x/a"], engine_binary="podman", linux=True)
    assert "/x/a:/pvc/workspace/a:O" in " ".join(cfg.mounts)


# ---------------------------------------------------------------------------
# mask_plan exposure
# ---------------------------------------------------------------------------


def test_build_run_config_exposes_mask_plan(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    cfg = build_run_config(
        live=True,
        live_mask=["node_modules"],
        nested=False,
        workspace=tmp_path,
        uid=1000,
        gid=1000,
        engine_binary="podman",
        linux=True,
        session_name="sess",
        live_mask_force=False,
    )
    assert len(cfg.mask_plan) == 1
    assert cfg.mask_plan[0].volume_name == "paude-mask-sess-workspace-node_modules"


def test_build_run_config_mount_dirs_exposes_mask_plan(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / "node_modules").mkdir(parents=True)
    cfg = build_run_config(
        live=False,
        live_mask=["node_modules"],
        nested=False,
        workspace=tmp_path,
        uid=1000,
        gid=1000,
        engine_binary="podman",
        linux=True,
        session_name="sess",
        live_mask_force=False,
        mount_dirs=[f"{proj}:proj"],
    )
    assert len(cfg.mask_plan) == 1
    assert cfg.mask_plan[0].volume_name == "paude-mask-sess-proj-node_modules"
    assert cfg.mask_plan[0].container_target == "/pvc/workspace/proj/node_modules"
