"""Nested mode: rootless podman-in-podman inside the agent container (podman+Linux)."""

from __future__ import annotations

from paude.backends.podman.exceptions import NestedModeUnsupportedError

__all__ = [
    "NestedModeUnsupportedError",
    "build_nested_run_flags",
    "nested_preconditions",
    "nested_userns",
]


def nested_preconditions(*, engine_binary: str, linux: bool) -> None:
    """Validate that nested mode can run here.

    Raises:
        NestedModeUnsupportedError: if not podman, or not Linux.
    """
    if engine_binary != "podman":
        raise NestedModeUnsupportedError(
            "Nested mode (--nested) requires the podman backend; "
            f"'{engine_binary}' is not supported."
        )
    if not linux:
        raise NestedModeUnsupportedError(
            "Nested mode (--nested) requires Linux (podman-in-podman is Linux-only)."
        )


def nested_userns(uid: int, gid: int) -> str:
    """Return the --userns value for nested mode (keep-id remap widened for inner uids).

    The size=65536 widens the subordinate UID range so the inner podman can map
    additional container UIDs inside the agent container.
    """
    return f"keep-id:uid={uid},gid={gid},size=65536"


def build_nested_run_flags() -> list[str]:
    """Return the extra `podman create` flags that enable rootless podman-in-podman.

    Empirically verified against the paude image: fuse + tun devices, SELinux label
    disabled, OCI masks removed, and CAP_SYS_ADMIN for inner mount/namespace ops.
    The inner podman remains rootless (no host-root escalation).
    """
    return [
        "--device", "/dev/fuse",
        "--device", "/dev/net/tun",
        "--security-opt", "label=disable",
        "--security-opt", "unmask=ALL",
        "--cap-add", "SYS_ADMIN",
    ]
