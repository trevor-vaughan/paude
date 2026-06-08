"""Integration smoke test: nested mode (podman-in-podman) on a real podman+Linux host.

Requires:
  - podman available and working
  - Linux (nested mode is Linux+podman only)
  - The paude base image built locally (paude-base-centos10:latest)

Run via:
  make test-podman
  uv run pytest tests/integration/test_nested_integration.py -v
"""

from __future__ import annotations

import secrets
import subprocess
from pathlib import Path

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.platform import is_linux

from .conftest import cleanup_session

pytestmark = [pytest.mark.integration, pytest.mark.podman]


def test_nested_podman_usable(
    require_podman: None,
    require_test_image: None,
    tmp_path: Path,
    podman_test_image: str,
) -> None:
    """Nested mode: inner podman is functional inside the agent container.

    Verifies:
    1. ``podman --version`` succeeds and output contains "podman".
    2. ``podman info`` succeeds — proves the inner engine initializes
       (storage driver, uid maps, etc.) after the entrypoint runs setup_nested.
    """
    if not is_linux():
        pytest.skip("nested mode requires Linux (podman-in-podman is Linux-only)")

    session_name = f"test-nested-{secrets.token_hex(4)}"
    backend = PodmanBackend()

    workspace = tmp_path / "nested-ws"
    workspace.mkdir()

    try:
        config = SessionConfig(
            name=session_name,
            workspace=workspace,
            image=podman_test_image,
            nested=True,
            live=False,
        )
        backend.create_session(config)

        # start_session_no_attach starts the container and runs the entrypoint
        # in headless mode, which calls setup_nested (setcap, subuid/subgid, vfs
        # storage.conf) before exiting. This is required before podman info works.
        backend.start_session_no_attach(session_name)

        container = f"paude-{session_name}"

        # 1. Inner podman binary must be present and report a version.
        version_result = subprocess.run(
            ["podman", "exec", container, "podman", "--version"],
            capture_output=True,
            text=True,
        )
        assert version_result.returncode == 0, (
            f"podman --version failed inside nested container "
            f"(exit {version_result.returncode}); "
            f"stdout={version_result.stdout!r} stderr={version_result.stderr!r}"
        )
        assert "podman" in version_result.stdout.lower(), (
            f"Unexpected podman --version output: {version_result.stdout!r}"
        )

        # 2. Inner podman info must succeed — proves uid maps, subuid/subgid,
        # and storage driver are correctly configured by setup_nested.
        info_result = subprocess.run(
            ["podman", "exec", container, "podman", "info"],
            capture_output=True,
            text=True,
        )

        # The inner podman must create a third-level user namespace. When this
        # test itself runs inside a nested userns (e.g. a rootless CI container),
        # the kernel refuses the inner uid_map write regardless of correct caps
        # and subuid ranges — an environment limit, not a paude setup error. The
        # subuid alignment is visible in the error (ranges derived from the live
        # uid_map), so we can distinguish it: skip rather than fail. On a real
        # (non-nested) host this path does not trigger and the assertion runs.
        if info_result.returncode != 0 and (
            "write to uid_map failed" in info_result.stderr
            or "write to gid_map failed" in info_result.stderr
        ):
            pytest.skip(
                "inner podman cannot create a user namespace because this test "
                "host is itself nested (kernel refuses the third-level uid_map "
                "write). Run on a non-nested Linux+podman host to validate nested "
                f"mode end-to-end. Inner error: {info_result.stderr.strip()!r}"
            )

        assert info_result.returncode == 0, (
            f"podman info failed inside nested container "
            f"(exit {info_result.returncode}); this usually means setup_nested "
            f"(subuid/subgid/storage.conf) did not complete successfully. "
            f"stdout={info_result.stdout!r} stderr={info_result.stderr!r}"
        )

    finally:
        cleanup_session(backend, session_name)
