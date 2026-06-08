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
    "MountEntry",
    "build_live_args",
    "build_mount_specs",
    "live_preconditions",
    "mount_suffix",
    "parse_mount_spec",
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


def mount_suffix(*, unowned: bool, read_only: bool) -> str:
    """Pick the podman bind suffix for a live mount.

    ``:O`` (ephemeral overlay) when the host dir is not owned by the invoking
    user — writes never reach the host, so ``read_only`` is redundant. Otherwise
    ``:ro,z`` for a read-only SELinux-relabeled bind, or ``:z`` for read-write.
    """
    if unowned:
        return "O"
    return "ro,z" if read_only else "z"


def parse_mount_spec(spec: str) -> tuple[str, str]:
    """Parse a --mount value into (host_path, container_name).

    "HOST:CONTAINER" -> (HOST, CONTAINER); "PATH" -> (PATH, basename(PATH)).
    The container name is a single path segment under /pvc/workspace.
    Raises ValueError on empty host, empty/invalid container name, or a
    container name containing '/'.
    """
    if not spec:
        raise ValueError("--mount value must not be empty")
    host, sep, container = spec.rpartition(":")
    if sep:
        host_path = host
        container_name = container
    else:
        host_path = spec
        container_name = Path(spec.rstrip("/")).name
    if not host_path:
        raise ValueError(f"--mount host path must not be empty: '{spec}'")
    if not container_name or "/" in container_name or container_name in (".", ".."):
        raise ValueError(
            f"--mount container name '{container_name}' is invalid: it must be a "
            "single path segment (no '/', not '.' or '..'). For a path with no "
            "usable basename, use --mount HOST:CONTAINER."
        )
    return host_path, container_name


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
    read_only: bool = False,
) -> LiveMountSpec:
    """Build the live-mount mount args and userns/user flags.

    The host workspace is bind-mounted at ``CONTAINER_WORKSPACE``. Suffix
    selection follows this priority:

    * ``workspace_unowned=True``: ``:O`` ephemeral overlay — the agent can read
      and write inside the container but writes do NOT persist to the host
      directory; ``read_only`` is redundant here and has no effect.
    * ``read_only=True`` (owned workspace): ``:ro,z`` — SELinux shared-label
      relabeling with a read-only bind; the host directory is never modified.
    * Otherwise: ``:z`` — SELinux shared-label relabeling with read-write access.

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
    suffix = mount_suffix(unowned=workspace_unowned, read_only=read_only)
    mounts: list[str] = ["-v", f"{workspace}:{CONTAINER_WORKSPACE}:{suffix}"]
    for name in mask_paths:
        mounts.extend(["-v", f"{CONTAINER_WORKSPACE}/{name}"])
    return LiveMountSpec(
        mounts=mounts,
        userns=f"keep-id:uid={uid},gid={gid}",
        user=f"{uid}:0",
    )


@dataclass(frozen=True)
class MountEntry:
    """One host directory to bind under ``CONTAINER_WORKSPACE``.

    Attributes:
        host_path: Absolute host directory to bind.
        container_name: Single path segment; mounts at ``CONTAINER_WORKSPACE/<name>``.
        unowned: True if the host dir is not owned by the invoking uid (uses ``:O``).
    """

    host_path: Path
    container_name: str
    unowned: bool


def build_mount_specs(
    entries: list[MountEntry],
    mask_paths: Sequence[str],
    *,
    uid: int,
    gid: int,
    read_only: bool = False,
) -> LiveMountSpec:
    """Build binds for multiple host dirs, each at ``CONTAINER_WORKSPACE/<name>``.

    Raises ValueError on duplicate container_name. Each dir gets its bind with the
    appropriate suffix (unowned -> :O, else read_only -> :ro,z, else :z) and the
    mask anonymous volumes under it. Shared userns/user (keep-id, {uid}:0), the
    same posture as :func:`build_live_args`.
    """
    mounts: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.container_name in seen:
            raise ValueError(
                f"Duplicate mount target '/pvc/workspace/{entry.container_name}'. "
                "Use --mount HOST:CONTAINER to give each directory a distinct "
                "in-container name."
            )
        seen.add(entry.container_name)
        suffix = mount_suffix(unowned=entry.unowned, read_only=read_only)
        target = f"{CONTAINER_WORKSPACE}/{entry.container_name}"
        mounts.extend(["-v", f"{entry.host_path}:{target}:{suffix}"])
        for name in mask_paths:
            mounts.extend(["-v", f"{target}/{name}"])
    return LiveMountSpec(
        mounts=mounts,
        userns=f"keep-id:uid={uid},gid={gid}",
        user=f"{uid}:0",
    )
