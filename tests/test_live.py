"""Tests for live-mount mode argument building and preconditions."""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.podman.live import (
    DEFAULT_LIVE_MASK,
    LiveModeUnsupportedError,
    MaskSource,
    MountEntry,
    build_live_args,
    build_mount_specs,
    live_preconditions,
    mount_suffix,
    parse_mount_spec,
    resolve_mask_plan,
)
from paude.constants import CONTAINER_WORKSPACE


def test_build_live_args_binds_workspace_with_z_label():
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000, session="s")
    assert ["-v", "/home/u/proj:/pvc/workspace:z"] == spec.mounts[:2]


def test_build_live_args_sets_keepid_userns_and_user():
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000, session="s")
    assert spec.userns == "keep-id:uid=1000,gid=1000"
    # Group 0, not the host gid: the image follows the OpenShift arbitrary-uid +
    # GID-0 pattern (group-writable /etc/passwd and /home/paude).
    assert spec.user == "1000:0"


def test_build_live_args_force_masks_each_path():
    spec = build_live_args(
        Path("/p"), ["node_modules", ".venv"], uid=1, gid=1, session="s", force=True
    )
    assert spec.mounts == [
        "-v", "/p:/pvc/workspace:z",
        "-v", f"paude-mask-s-workspace-node_modules:{CONTAINER_WORKSPACE}/node_modules:z",
        "-v", f"paude-mask-s-workspace-venv:{CONTAINER_WORKSPACE}/.venv:z",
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


def test_build_live_args_skips_absent_default_masks():
    # When the default mask dirs do not exist and no force, only the workspace bind is emitted.
    spec = build_live_args(Path("/p"), DEFAULT_LIVE_MASK, uid=1, gid=1, session="s")
    assert "-v" in spec.mounts
    assert spec.mounts[:2] == ["-v", "/p:/pvc/workspace:z"]
    assert spec.mask_plan == []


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
    spec = build_live_args(Path("/home/u/proj"), [], uid=1000, gid=1000, session="s")
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:z"]


def test_build_live_args_unowned_uses_overlay():
    """workspace_unowned=True must switch to :O ephemeral overlay suffix."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000, session="s", workspace_unowned=True
    )
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:O"]


def test_build_live_args_unowned_workspace_still_masks(tmp_path: Path) -> None:
    """Masking is orthogonal to the :O overlay: an unowned workspace still gets
    its mask named volume with the shared :z label."""
    (tmp_path / "node_modules").mkdir()
    spec = build_live_args(
        tmp_path,
        ["node_modules"],
        uid=1000,
        gid=1000,
        session="s",
        workspace_unowned=True,
    )
    # workspace bind uses the :O ephemeral overlay...
    assert spec.mounts[:2] == ["-v", f"{tmp_path}:{CONTAINER_WORKSPACE}:O"]
    # ...and the mask is still emitted as a :z named volume, not skipped.
    assert (
        f"paude-mask-s-workspace-node_modules:{CONTAINER_WORKSPACE}/node_modules:z"
        in spec.mounts
    )
    assert len(spec.mask_plan) == 1


def test_build_mount_specs_unowned_entry_still_masks(tmp_path: Path) -> None:
    """An unowned --mount entry (:O overlay bind) still gets its mask named
    volume with the shared :z label."""
    proj = tmp_path / "proj"
    (proj / "node_modules").mkdir(parents=True)
    entry = MountEntry(host_path=proj, container_name="proj", unowned=True)
    spec = build_mount_specs(
        [entry], ["node_modules"], uid=1000, gid=1000, session="s"
    )
    # entry bind uses :O for the unowned dir...
    assert f"{proj}:{CONTAINER_WORKSPACE}/proj:O" in spec.mounts
    # ...and the mask is still emitted as a :z named volume.
    assert (
        f"paude-mask-s-proj-node_modules:{CONTAINER_WORKSPACE}/proj/node_modules:z"
        in spec.mounts
    )
    assert len(spec.mask_plan) == 1


# ---------------------------------------------------------------------------
# read_only suffix matrix
# ---------------------------------------------------------------------------


def test_build_live_args_read_only_owned_uses_ro_z():
    """read_only=True on an owned workspace must produce :ro,z bind."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000, session="s", read_only=True
    )
    assert spec.mounts[:2] == ["-v", "/home/u/proj:/pvc/workspace:ro,z"]


def test_build_live_args_read_only_unowned_uses_overlay():
    """read_only=True on an unowned workspace still uses :O (overlay already protects host)."""
    spec = build_live_args(
        Path("/home/u/proj"), [], uid=1000, gid=1000, session="s",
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
        [_entry("/x/a", "a"), _entry("/y/b", "b")], [], uid=1000, gid=1000, session="s"
    )
    assert spec.mounts == [
        "-v", "/x/a:/pvc/workspace/a:z",
        "-v", "/y/b:/pvc/workspace/b:z",
    ]


def test_build_mount_specs_userns_and_user():
    spec = build_mount_specs([_entry("/x/a", "a")], [], uid=1000, gid=1000, session="s")
    assert spec.userns == "keep-id:uid=1000,gid=1000"
    assert spec.user == "1000:0"


def test_build_mount_specs_masks_under_each_dir():
    spec = build_mount_specs(
        [_entry("/x/a", "a"), _entry("/y/b", "b")],
        ["node_modules"],
        uid=1,
        gid=1,
        session="s",
        force=True,
    )
    assert spec.mounts == [
        "-v", "/x/a:/pvc/workspace/a:z",
        "-v", "/y/b:/pvc/workspace/b:z",
        "-v", f"paude-mask-s-a-node_modules:{CONTAINER_WORKSPACE}/a/node_modules:z",
        "-v", f"paude-mask-s-b-node_modules:{CONTAINER_WORKSPACE}/b/node_modules:z",
    ]


def test_build_mount_specs_unowned_entry_uses_overlay():
    spec = build_mount_specs(
        [_entry("/x/a", "a", unowned=True)], [], uid=1, gid=1, session="s"
    )
    assert spec.mounts[:2] == ["-v", "/x/a:/pvc/workspace/a:O"]


def test_build_mount_specs_read_only_uses_ro_z():
    spec = build_mount_specs(
        [_entry("/x/a", "a")], [], uid=1, gid=1, session="s", read_only=True
    )
    assert spec.mounts[:2] == ["-v", "/x/a:/pvc/workspace/a:ro,z"]


def test_build_mount_specs_duplicate_container_name_raises():
    with pytest.raises(ValueError, match="Duplicate mount target"):
        build_mount_specs(
            [_entry("/x/src", "src"), _entry("/y/src", "src")],
            [],
            uid=1,
            gid=1,
            session="s",
        )


# ---------------------------------------------------------------------------
# resolve_mask_plan
# ---------------------------------------------------------------------------

def _src(host: Path, segment: str = "workspace") -> MaskSource:
    return MaskSource(
        host_path=host, container_base=CONTAINER_WORKSPACE, segment=segment
    )


def test_mask_when_dir_exists(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    plan = resolve_mask_plan(
        [_src(tmp_path)], ["node_modules"], session="s", force=False
    )
    assert [m.container_target for m in plan] == [
        f"{CONTAINER_WORKSPACE}/node_modules"
    ]
    assert plan[0].host_mountpoint == str(tmp_path / "node_modules")
    assert plan[0].volume_name == "paude-mask-s-workspace-node_modules"


def test_mask_when_marker_present(tmp_path: Path) -> None:
    (tmp_path / "Cargo.toml").write_text("[package]\n")
    plan = resolve_mask_plan([_src(tmp_path)], ["target"], session="s", force=False)
    assert [m.host_mountpoint for m in plan] == [str(tmp_path / "target")]


def test_no_mask_when_neither(tmp_path: Path) -> None:
    plan = resolve_mask_plan(
        [_src(tmp_path)], ["node_modules", ".venv", "target"], session="s", force=False
    )
    assert plan == []


def test_force_masks_regardless(tmp_path: Path) -> None:
    plan = resolve_mask_plan(
        [_src(tmp_path)], ["node_modules"], session="s", force=True
    )
    assert len(plan) == 1
    assert plan[0].volume_name == "paude-mask-s-workspace-node_modules"


def test_sanitize_strips_leading_dash(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    src = MaskSource(
        host_path=tmp_path,
        container_base=CONTAINER_WORKSPACE,
        segment="-weird",
    )
    plan = resolve_mask_plan([src], ["node_modules"], session="s", force=False)
    # no leading dash and no double-dash from the segment
    assert plan[0].volume_name == "paude-mask-s-weird-node_modules"


def test_container_base_trailing_slash_no_double_slash(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    src = MaskSource(
        host_path=tmp_path,
        container_base=f"{CONTAINER_WORKSPACE}/",
        segment="workspace",
    )
    plan = resolve_mask_plan([src], ["node_modules"], session="s", force=False)
    assert plan[0].container_target == f"{CONTAINER_WORKSPACE}/node_modules"


def test_venv_markers(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("")
    plan = resolve_mask_plan([_src(tmp_path)], [".venv"], session="s", force=False)
    # leading dot stripped in the volume segment
    assert plan[0].volume_name == "paude-mask-s-workspace-venv"
    assert plan[0].host_mountpoint == str(tmp_path / ".venv")


def test_unrelated_marker_does_not_trigger(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}")
    plan = resolve_mask_plan([_src(tmp_path)], ["target"], session="s", force=False)
    assert plan == []  # package.json justifies node_modules, not target


def test_mount_segment_in_target_and_name(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    src = MaskSource(
        host_path=tmp_path,
        container_base=f"{CONTAINER_WORKSPACE}/proj",
        segment="proj",
    )
    plan = resolve_mask_plan([src], ["node_modules"], session="s", force=False)
    assert plan[0].container_target == f"{CONTAINER_WORKSPACE}/proj/node_modules"
    assert plan[0].volume_name == "paude-mask-s-proj-node_modules"


# ---------------------------------------------------------------------------
# Task 2: named-volume mask args wired into build_live_args / build_mount_specs
# ---------------------------------------------------------------------------


def test_build_live_args_uses_named_volume_with_z(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    spec = build_live_args(
        tmp_path, ["node_modules"], uid=1000, gid=1000, session="s"
    )
    assert "-v" in spec.mounts
    assert f"paude-mask-s-workspace-node_modules:{CONTAINER_WORKSPACE}/node_modules:z" in spec.mounts
    # no anonymous mask arg (a bare container path) remains
    assert all(":" in m or m == "-v" for m in spec.mounts)
    assert len(spec.mask_plan) == 1
    assert spec.mask_plan[0].volume_name == "paude-mask-s-workspace-node_modules"


def test_build_live_args_no_mask_when_absent(tmp_path: Path) -> None:
    spec = build_live_args(
        tmp_path, ["node_modules"], uid=1000, gid=1000, session="s"
    )
    assert spec.mask_plan == []
    # only the workspace bind, no mask -v pairs
    assert spec.mounts == ["-v", f"{tmp_path}:{CONTAINER_WORKSPACE}:z"]


def test_build_mount_specs_named_volumes(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / "node_modules").mkdir(parents=True)
    entry = MountEntry(host_path=proj, container_name="proj", unowned=False)
    spec = build_mount_specs([entry], ["node_modules"], uid=1000, gid=1000, session="s")
    assert f"paude-mask-s-proj-node_modules:{CONTAINER_WORKSPACE}/proj/node_modules:z" in spec.mounts
    assert spec.mask_plan[0].host_mountpoint == str(proj / "node_modules")
