"""Tests for live-mount mode argument building and preconditions."""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.podman.live import (
    DEFAULT_LIVE_MASK,
    LiveModeUnsupportedError,
    build_live_args,
    live_preconditions,
)


def test_build_live_args_binds_workspace_with_z_label():
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000)
    assert ["-v", "/home/u/proj:/pvc/workspace:z"] == spec.mounts[:2]


def test_build_live_args_sets_keepid_userns_and_user():
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000)
    assert spec.userns == "keep-id:uid=1000,gid=1000"
    # Group 0, not the host gid: the image follows the OpenShift arbitrary-uid +
    # GID-0 pattern (group-writable /etc/passwd and /home/paude).
    assert spec.user == "1000:0"


def test_build_live_args_masks_each_path_with_anonymous_volume():
    spec = build_live_args(Path("/p"), ["node_modules", ".venv"], uid=1, gid=1)
    assert spec.mounts == [
        "-v", "/p:/pvc/workspace:z",
        "-v", "/pvc/workspace/node_modules",
        "-v", "/pvc/workspace/.venv",
    ]


def test_default_mask_is_node_modules_venv_target():
    assert DEFAULT_LIVE_MASK == ("node_modules", ".venv", "target")


def test_live_preconditions_ok_on_podman_linux():
    live_preconditions(engine_binary="podman", linux=True)  # no raise


def test_live_preconditions_rejects_docker():
    with pytest.raises(LiveModeUnsupportedError, match="podman"):
        live_preconditions(engine_binary="docker", linux=True)


def test_live_preconditions_rejects_non_linux():
    with pytest.raises(LiveModeUnsupportedError, match="Linux"):
        live_preconditions(engine_binary="podman", linux=False)


def test_build_live_args_accepts_default_mask_tuple_directly():
    spec = build_live_args(Path("/p"), DEFAULT_LIVE_MASK, uid=1, gid=1)
    assert "-v" in spec.mounts
    assert "/pvc/workspace/node_modules" in spec.mounts
    assert "/pvc/workspace/.venv" in spec.mounts
    assert "/pvc/workspace/target" in spec.mounts


def test_sessionconfig_live_defaults_off():
    from paude.backends.base import SessionConfig

    cfg = SessionConfig(name="x", workspace=Path("/tmp"), image="img")
    assert cfg.live is False
    assert cfg.live_mask == []


# ---------------------------------------------------------------------------
# workspace_unowned suffix selection
# ---------------------------------------------------------------------------


def test_build_live_args_owned_uses_z():
    """Default (workspace_unowned omitted) must use :z SELinux label."""
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000)
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:z"]


def test_build_live_args_unowned_uses_overlay():
    """workspace_unowned=True must switch to :O ephemeral overlay suffix."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000, workspace_unowned=True
    )
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:O"]


# ---------------------------------------------------------------------------
# read_only suffix matrix
# ---------------------------------------------------------------------------


def test_build_live_args_read_only_owned_uses_ro_z():
    """read_only=True on an owned workspace must produce :ro,z bind."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000, read_only=True
    )
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:ro,z"]


def test_build_live_args_read_only_unowned_uses_overlay():
    """read_only=True on an unowned workspace still uses :O (overlay already protects host)."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000,
        workspace_unowned=True, read_only=True,
    )
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:O"]
