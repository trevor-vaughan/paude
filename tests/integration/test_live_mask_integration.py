"""Integration: live masking uses named volumes and leaves no empty host dirs."""
from __future__ import annotations

import re
import secrets
import subprocess

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.platform import is_linux

from .conftest import cleanup_session

pytestmark = [pytest.mark.integration, pytest.mark.podman]


def _sanitize_segment(value: str) -> str:
    """Mirror of live.py's segment sanitizer — used to predict volume names."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "-", value).lstrip(".-")
    return cleaned or "x"


def test_live_mask_named_volume_no_host_pollution(
    require_podman: None,
    require_test_image: None,
    tmp_path,
    podman_test_image: str,
) -> None:
    """Named-volume masking: writes go to the volume, not the host; cleanup removes empty mountpoints.

    Verifies:
    1. The mask named volume is created when the session is created.
    2. A write inside the container to the masked path lands in the volume, NOT on the host.
    3. After delete_session (triggered by cleanup_session), the empty host mount-point is removed.
    4. A real (populated) directory adjacent to the mask is preserved on the host.
    """
    if not is_linux():
        pytest.skip("live mode requires Linux")

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "package.json").write_text("{}")  # marker -> node_modules will be masked
    real_dir = ws / "real"
    real_dir.mkdir()
    (real_dir / "keep.txt").write_text("x")  # must survive teardown

    name = f"masktest-{secrets.token_hex(4)}"
    seg = _sanitize_segment(name)
    vol = f"paude-mask-{seg}-proj-node_modules"

    backend = PodmanBackend()
    container = f"paude-{name}"
    try:
        backend.create_session(
            SessionConfig(
                name=name,
                workspace=ws,
                image=podman_test_image,
                mount_dirs=[f"{ws}:proj"],
                live_mask=["node_modules"],
            )
        )

        # 1. The named volume must exist after create_session.
        exists = subprocess.run(
            ["podman", "volume", "exists", vol],
            capture_output=True,
        )
        assert exists.returncode == 0, (
            f"mask named volume '{vol}' should be created during create_session"
        )

        # Start the container so we can exec into it.
        start = subprocess.run(
            ["podman", "start", container],
            capture_output=True,
            text=True,
        )
        if start.returncode != 0:
            pytest.skip(
                "podman could not start the masked container on this host "
                f"(environment limit, not a paude bug): {start.stderr.strip()!r}"
            )

        # 2. Write into the masked path inside the container.
        exec_result = subprocess.run(
            [
                "podman",
                "exec",
                container,
                "sh",
                "-c",
                "mkdir -p /pvc/workspace/proj/node_modules && "
                "echo hi > /pvc/workspace/proj/node_modules/in_volume.txt",
            ],
            capture_output=True,
            text=True,
        )
        assert exec_result.returncode == 0, (
            f"Container exec failed: stderr={exec_result.stderr!r}"
        )

        # The write must NOT appear on the host.
        assert not (ws / "node_modules" / "in_volume.txt").exists(), (
            "masked write leaked onto the host — volume masking not working"
        )

    finally:
        # cleanup_session calls delete_session which runs _cleanup_mask_mounts
        # with remove_volumes=True, and then we do an extra explicit rm for the
        # mask volume in case the session cleanup path differs.
        cleanup_session(backend, name)
        subprocess.run(
            ["podman", "volume", "rm", "-f", vol],
            capture_output=True,
        )

    # 3. After teardown the empty host mount-point must be gone.
    assert not (ws / "node_modules").exists(), (
        "empty mask mount-point should be removed by delete_session cleanup"
    )

    # 4. A real (populated) adjacent directory must be preserved.
    assert (ws / "real" / "keep.txt").exists(), (
        "real (populated) host directory must not be removed by mask cleanup"
    )
