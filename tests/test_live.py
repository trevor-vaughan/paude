"""Tests for live-mount mode argument building and preconditions."""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.podman.live import (
    DEFAULT_LIVE_MASK,
    LiveModeUnsupportedError,
    MountEntry,
    build_live_args,
    build_mount_specs,
    live_preconditions,
    mount_suffix,
    parse_mount_spec,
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


# ---------------------------------------------------------------------------
# mount_suffix helper
# ---------------------------------------------------------------------------


def test_mount_suffix_owned_rw_is_z():
    assert mount_suffix(unowned=False, read_only=False) == "z"


def test_mount_suffix_owned_ro_is_ro_z():
    assert mount_suffix(unowned=False, read_only=True) == "ro,z"


def test_mount_suffix_unowned_is_overlay():
    assert mount_suffix(unowned=True, read_only=False) == "O"


def test_mount_suffix_unowned_read_only_still_overlay():
    assert mount_suffix(unowned=True, read_only=True) == "O"


# ---------------------------------------------------------------------------
# parse_mount_spec
# ---------------------------------------------------------------------------


def test_parse_mount_spec_plain_path_uses_basename():
    assert parse_mount_spec("/home/u/proj") == ("/home/u/proj", "proj")


def test_parse_mount_spec_host_container_form():
    assert parse_mount_spec("/h:cust") == ("/h", "cust")


def test_parse_mount_spec_trailing_slash_basename():
    assert parse_mount_spec("/home/u/proj/") == ("/home/u/proj/", "proj")


def test_parse_mount_spec_rejects_empty():
    with pytest.raises(ValueError, match="must not be empty"):
        parse_mount_spec("")


def test_parse_mount_spec_rejects_empty_host():
    with pytest.raises(ValueError, match="host path must not be empty"):
        parse_mount_spec(":cust")


def test_parse_mount_spec_rejects_empty_container():
    with pytest.raises(ValueError, match="container name"):
        parse_mount_spec("/h:")


def test_parse_mount_spec_rejects_container_with_slash():
    with pytest.raises(ValueError, match="container name"):
        parse_mount_spec("/h:a/b")


def test_parse_mount_spec_rejects_container_dotdot():
    with pytest.raises(ValueError, match="container name"):
        parse_mount_spec("/h:..")


def test_parse_mount_spec_rejects_root_path_no_basename():
    with pytest.raises(ValueError, match="container name"):
        parse_mount_spec("/")


# ---------------------------------------------------------------------------
# build_mount_specs
# ---------------------------------------------------------------------------


def _entry(host: str, name: str, unowned: bool = False) -> MountEntry:
    return MountEntry(host_path=Path(host), container_name=name, unowned=unowned)


def test_build_mount_specs_two_dirs_bind_with_z():
    spec = build_mount_specs(
        [_entry("/x/a", "a"), _entry("/y/b", "b")], [], uid=1000, gid=1000
    )
    assert spec.mounts == [
        "-v", "/x/a:/pvc/workspace/a:z",
        "-v", "/y/b:/pvc/workspace/b:z",
    ]


def test_build_mount_specs_userns_and_user():
    spec = build_mount_specs([_entry("/x/a", "a")], [], uid=1000, gid=1000)
    assert spec.userns == "keep-id:uid=1000,gid=1000"
    assert spec.user == "1000:0"


def test_build_mount_specs_masks_under_each_dir():
    spec = build_mount_specs(
        [_entry("/x/a", "a"), _entry("/y/b", "b")],
        ["node_modules"],
        uid=1,
        gid=1,
    )
    assert spec.mounts == [
        "-v", "/x/a:/pvc/workspace/a:z",
        "-v", "/pvc/workspace/a/node_modules",
        "-v", "/y/b:/pvc/workspace/b:z",
        "-v", "/pvc/workspace/b/node_modules",
    ]


def test_build_mount_specs_unowned_entry_uses_overlay():
    spec = build_mount_specs(
        [_entry("/x/a", "a", unowned=True)], [], uid=1, gid=1
    )
    assert spec.mounts[:2] == ["-v", "/x/a:/pvc/workspace/a:O"]


def test_build_mount_specs_read_only_uses_ro_z():
    spec = build_mount_specs(
        [_entry("/x/a", "a")], [], uid=1, gid=1, read_only=True
    )
    assert spec.mounts[:2] == ["-v", "/x/a:/pvc/workspace/a:ro,z"]


def test_build_mount_specs_duplicate_container_name_raises():
    with pytest.raises(ValueError, match="Duplicate mount target"):
        build_mount_specs(
            [_entry("/x/src", "src"), _entry("/y/src", "src")],
            [],
            uid=1,
            gid=1,
        )
