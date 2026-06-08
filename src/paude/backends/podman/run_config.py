"""Compose podman run configuration for live and nested modes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from paude.backends.podman.live import build_live_args, live_preconditions
from paude.backends.podman.nested import (
    build_nested_run_flags,
    nested_preconditions,
    nested_userns,
)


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
) -> RunConfig:
    """Compose mounts + userns/user + extra run flags for live and/or nested modes.

    Both modes run as ``{uid}:0`` (group 0) and use a keep-id userns. Live adds the
    workspace bind + mask volumes; nested widens the userns (``size=65536``) and adds
    device/security/cap flags. When both are set they compose: live's mounts plus
    nested's userns and run flags. When neither is set, the result is all-empty/None
    (default behavior unchanged).
    """
    mounts: list[str] = []
    userns: str | None = None
    user: str | None = None
    run_flags: list[str] = []

    if live:
        live_preconditions(engine_binary=engine_binary, linux=linux)
        spec = build_live_args(workspace, live_mask, uid=uid, gid=gid)
        mounts.extend(spec.mounts)
        userns = spec.userns
        user = spec.user
    if nested:
        nested_preconditions(engine_binary=engine_binary, linux=linux)
        userns = nested_userns(uid, gid)  # size=65536 supersedes live's userns
        user = f"{uid}:0"
        run_flags.extend(build_nested_run_flags())

    return RunConfig(mounts=mounts, userns=userns, user=user, run_flags=run_flags)
