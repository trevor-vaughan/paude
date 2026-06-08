"""Live-mount mode: bind-mount the host workspace as the host UID (podman+Linux)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from paude.backends.podman.exceptions import LiveModeUnsupportedError
from paude.constants import CONTAINER_WORKSPACE

__all__ = [
    "DEFAULT_LIVE_MASK",
    "LiveModeUnsupportedError",
    "LiveMountSpec",
    "build_live_args",
    "live_preconditions",
]

DEFAULT_LIVE_MASK: tuple[str, ...] = ("node_modules", ".venv", "target")


@dataclass(frozen=True)
class LiveMountSpec:
    """Podman flags for live-mount mode.

    Attributes:
        mounts: ``-v`` mount arguments (workspace bind first, then mask volumes).
        userns: value for ``--userns`` (keep-id remap to the host UID/GID).
        user: value for ``--user`` (host uid, group 0).
    """

    mounts: list[str] = field(default_factory=list)
    userns: str = ""
    user: str = ""


def live_preconditions(*, engine_binary: str, linux: bool) -> None:
    """Validate that live-mount mode can run here.

    Raises:
        LiveModeUnsupportedError: if not podman, or not Linux.
    """
    if engine_binary != "podman":
        raise LiveModeUnsupportedError(
            "Live-mount mode (--live) requires the podman backend; "
            f"'{engine_binary}' is not supported."
        )
    if not linux:
        raise LiveModeUnsupportedError(
            "Live-mount mode (--live) requires Linux "
            "(podman --userns=keep-id is Linux-only)."
        )


def build_live_args(
    workspace: Path,
    mask_paths: Sequence[str],
    *,
    uid: int,
    gid: int,
    workspace_unowned: bool = False,
) -> LiveMountSpec:
    """Build the live-mount mount args and userns/user flags.

    The host workspace is bind-mounted at ``CONTAINER_WORKSPACE``. When the
    workspace is owned by the invoking user (``workspace_unowned=False``, the
    default) the bind uses ``:z`` for SELinux shared-label relabeling. When the
    workspace is owned by a different user (``workspace_unowned=True``) podman's
    ``:O`` ephemeral overlay is used instead: the agent can read and write files
    inside the container, but those writes land in a temporary upper layer and are
    NOT persisted back to the host directory.

    Each mask path is shadowed by a per-session anonymous volume so
    container-side dependency installs do not collide with the host's.

    ``--userns=keep-id`` remaps the host uid/gid so the agent's writes land on the
    host owned by the invoking user. The process runs as ``{uid}:0`` (group 0), not
    the host gid: the image is built for the OpenShift "arbitrary uid + GID 0"
    pattern (``useradd -g 0``, group-writable ``/etc/passwd`` and ``/home/paude``),
    so GID 0 is what lets the entrypoint register a passwd entry and write HOME when
    the host uid differs from the image's ``paude`` uid. Running as the host gid
    instead breaks agent startup in that case.
    """
    suffix = "O" if workspace_unowned else "z"
    mounts: list[str] = ["-v", f"{workspace}:{CONTAINER_WORKSPACE}:{suffix}"]
    for name in mask_paths:
        mounts.extend(["-v", f"{CONTAINER_WORKSPACE}/{name}"])
    return LiveMountSpec(
        mounts=mounts,
        userns=f"keep-id:uid={uid},gid={gid}",
        user=f"{uid}:0",
    )
