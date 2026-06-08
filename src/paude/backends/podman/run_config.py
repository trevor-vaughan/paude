"""Compose podman run configuration for live and nested modes."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from paude.backends.podman.live import build_live_args, live_preconditions
from paude.backends.podman.nested import (
    build_nested_run_flags,
    nested_preconditions,
    nested_userns,
)


def workspace_is_unowned(workspace: Path, *, uid: int) -> bool:
    """True if the workspace dir is not owned by ``uid`` (or the test seam forces it).

    A workspace owned by another user cannot be SELinux-relabeled (``:z``); callers
    switch such binds to an ephemeral ``:O`` overlay. The PAUDE_FORCE_UNOWNED_MOUNTS=1
    env var forces this on for testing without a real unowned directory.
    """
    if os.environ.get("PAUDE_FORCE_UNOWNED_MOUNTS") == "1":
        return True
    try:
        return os.stat(workspace).st_uid != uid
    except OSError:
        return False


@dataclass(frozen=True)
class RunConfig:
    """Extra podman run configuration derived from a session's mode flags."""

    mounts: list[str] = field(default_factory=list)
    userns: str | None = None
    user: str | None = None
    run_flags: list[str] = field(default_factory=list)


def build_run_config(
    *,
    live: bool,
    live_mask: list[str],
    nested: bool,
    workspace: Path,
    uid: int,
    gid: int,
    engine_binary: str,
    linux: bool,
    read_only: bool = False,
) -> RunConfig:
    """Compose mounts + userns/user + extra run flags for live and/or nested modes.

    Both modes run as ``{uid}:0`` (group 0) and use a keep-id userns. Live adds the
    workspace bind + mask volumes; nested widens the userns (``size=65536``) and adds
    device/security/cap flags. When both are set they compose: live's mounts plus
    nested's userns and run flags. When neither is set, the result is all-empty/None
    (default behavior unchanged).

    ``read_only`` only applies in live mode; it is silently ignored otherwise.
    """
    mounts: list[str] = []
    userns: str | None = None
    user: str | None = None
    run_flags: list[str] = []

    if live:
        live_preconditions(engine_binary=engine_binary, linux=linux)
        unowned = workspace_is_unowned(workspace, uid=uid)
        if unowned:
            print(
                "Warning: workspace is not owned by your user; --live edits use an "
                "ephemeral overlay and will NOT persist to the host directory.",
                file=sys.stderr,
            )
        spec = build_live_args(
            workspace, live_mask, uid=uid, gid=gid,
            workspace_unowned=unowned, read_only=read_only,
        )
        mounts.extend(spec.mounts)
        userns = spec.userns
        user = spec.user
    if nested:
        nested_preconditions(engine_binary=engine_binary, linux=linux)
        userns = nested_userns(uid, gid)  # size=65536 supersedes live's userns
        user = f"{uid}:0"
        run_flags.extend(build_nested_run_flags())

    return RunConfig(mounts=mounts, userns=userns, user=user, run_flags=run_flags)
