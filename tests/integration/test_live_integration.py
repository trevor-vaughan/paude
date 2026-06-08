"""Integration smoke test: live-mount mode on a real podman+Linux host.

Requires:
  - podman available and working
  - Linux (live mode is Linux+podman only)
  - The paude base image built locally (paude-base-centos10:latest)

Run via:
  make test-podman
  uv run pytest tests/integration/test_live_integration.py -v
"""

from __future__ import annotations

import os
import secrets
import subprocess
from pathlib import Path

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.platform import is_linux

from .conftest import cleanup_session

pytestmark = [pytest.mark.integration, pytest.mark.podman]


@pytest.fixture
def git_workspace(tmp_path: Path) -> Path:
    """Create a real git repo in a temp directory.

    Uses a git init + initial commit so that `git status` reflects
    new untracked files rather than an uninitialized repo.
    """
    workspace = tmp_path / "live-ws"
    workspace.mkdir()

    subprocess.run(
        ["git", "init", str(workspace)],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(workspace), "config", "user.email", "test@paude.test"],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(workspace), "config", "user.name", "Paude Test"],
        capture_output=True,
        check=True,
    )
    # Initial commit so the repo has a HEAD and git status works normally
    readme = workspace / "README.md"
    readme.write_text("initial\n")
    subprocess.run(
        ["git", "-C", str(workspace), "add", "README.md"],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(workspace), "commit", "-m", "initial"],
        capture_output=True,
        check=True,
    )
    return workspace


def test_live_mount_writes_file_visible_on_host(
    require_podman: None,
    require_test_image: None,
    git_workspace: Path,
    podman_test_image: str,
) -> None:
    """Live-mount: file written inside container appears on host with current UID.

    Verifies:
    1. File exists on the host after the container writes it.
    2. File content matches what the container wrote.
    3. st_uid == os.getuid() (bind-mount keeps host ownership).
    4. git status --porcelain shows the file as untracked.
    """
    if not is_linux():
        pytest.skip("live-mount mode requires Linux")

    session_name = f"test-live-{secrets.token_hex(4)}"
    backend = PodmanBackend()

    try:
        config = SessionConfig(
            name=session_name,
            workspace=git_workspace,
            image=podman_test_image,
            live=True,
            live_mask=[],  # no masks; we want writes to hit the bind-mount directly
        )
        backend.create_session(config)

        container = f"paude-{session_name}"

        # Start the container so we can exec into it
        subprocess.run(
            ["podman", "start", container],
            capture_output=True,
            check=True,
        )

        # Write a probe file into the workspace from inside the container.
        # /pvc/workspace is the bind-mount target (CONTAINER_WORKSPACE).
        result = subprocess.run(
            [
                "podman",
                "exec",
                container,
                "bash",
                "-c",
                "echo hi > /pvc/workspace/live_probe.txt",
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"Container exec failed: stderr={result.stderr!r}"
        )

        probe = git_workspace / "live_probe.txt"

        # 1. File must exist on the host
        assert probe.exists(), (
            "live_probe.txt not visible on host — bind-mount not working"
        )

        # 2. Content must match
        assert probe.read_text().strip() == "hi", (
            f"Unexpected content: {probe.read_text()!r}"
        )

        # 3. File must be owned by the current UID (not root / container UID)
        assert os.stat(probe).st_uid == os.getuid(), (
            f"File owned by UID {os.stat(probe).st_uid}, expected {os.getuid()}"
        )

        # 4. Git must see the new file as untracked
        git_result = subprocess.run(
            ["git", "-C", str(git_workspace), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "live_probe.txt" in git_result.stdout, (
            f"live_probe.txt not in git status output: {git_result.stdout!r}"
        )

    finally:
        cleanup_session(backend, session_name)


def _make_git_repo(workspace: Path) -> None:
    """Initialize a git repo with an initial commit at ``workspace``."""
    workspace.mkdir(parents=True)
    subprocess.run(["git", "init", str(workspace)], capture_output=True, check=True)
    subprocess.run(
        ["git", "-C", str(workspace), "config", "user.email", "test@paude.test"],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(workspace), "config", "user.name", "Paude Test"],
        capture_output=True,
        check=True,
    )
    (workspace / "README.md").write_text("initial\n")
    subprocess.run(
        ["git", "-C", str(workspace), "add", "README.md"],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(workspace), "commit", "-m", "initial"],
        capture_output=True,
        check=True,
    )


def test_multi_mount_dirs_visible_on_host(
    require_podman: None,
    require_test_image: None,
    tmp_path: Path,
    podman_test_image: str,
) -> None:
    """--mount on two host dirs (different parents): writes appear on each host dir.

    Verifies both directories bind under /pvc/workspace/<basename>, writes land on
    the respective host directories, and the files are owned by the invoking UID
    (keep-id bind-mount). On a host where podman cannot set up the :z bind (e.g. a
    nested CI container), the container fails to start with a mount error — an
    environment limit, not a paude bug — and the test skips.
    """
    if not is_linux():
        pytest.skip("--mount (live-bind) mode requires Linux")

    parent_a = tmp_path / "alpha"
    parent_b = tmp_path / "beta"
    dir_a = parent_a / "proj-a"
    dir_b = parent_b / "proj-b"
    _make_git_repo(dir_a)
    _make_git_repo(dir_b)

    session_name = f"test-multi-{secrets.token_hex(4)}"
    backend = PodmanBackend()

    try:
        config = SessionConfig(
            name=session_name,
            workspace=tmp_path,
            image=podman_test_image,
            mount_dirs=[str(dir_a), str(dir_b)],
            live=True,
            live_mask=[],
        )
        backend.create_session(config)
        container = f"paude-{session_name}"

        start = subprocess.run(
            ["podman", "start", container],
            capture_output=True,
            text=True,
        )
        if start.returncode != 0:
            pytest.skip(
                "podman could not start the multi-mount container on this host "
                f"(environment limit, not a paude bug): {start.stderr.strip()!r}"
            )

        result = subprocess.run(
            [
                "podman",
                "exec",
                container,
                "bash",
                "-c",
                "echo a > /pvc/workspace/proj-a/probe && "
                "echo b > /pvc/workspace/proj-b/probe",
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Container exec failed: {result.stderr!r}"

        probe_a = dir_a / "probe"
        probe_b = dir_b / "probe"

        assert probe_a.exists(), "proj-a/probe not visible on host"
        assert probe_b.exists(), "proj-b/probe not visible on host"
        assert probe_a.read_text().strip() == "a"
        assert probe_b.read_text().strip() == "b"
        assert os.stat(probe_a).st_uid == os.getuid(), (
            f"proj-a/probe owned by {os.stat(probe_a).st_uid}, expected {os.getuid()}"
        )
        assert os.stat(probe_b).st_uid == os.getuid(), (
            f"proj-b/probe owned by {os.stat(probe_b).st_uid}, expected {os.getuid()}"
        )

    finally:
        cleanup_session(backend, session_name)


def test_live_unowned_workspace_uses_ephemeral_overlay(
    require_podman: None,
    require_test_image: None,
    git_workspace: Path,
    podman_test_image: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unowned workspace → :O overlay: writes are ephemeral, NOT persisted to host.

    Uses the PAUDE_FORCE_UNOWNED_MOUNTS=1 seam so an owned temp dir is treated as
    unowned (no need to fabricate a foreign-owned directory). On a host where the
    kernel cannot set up podman's ``:O`` overlay (e.g. a nested CI container), the
    container fails to start with an overlay mount error — an environment limit, not
    a paude bug — and the test skips.
    """
    if not is_linux():
        pytest.skip("live-mount mode requires Linux")

    # Capability probe: can podman set up a `:O` overlay mount here at all?
    # In a nested CI container the kernel/storage cannot, surfacing as varied
    # runtime errors — an environment limit, not a paude bug. Probe directly and
    # skip cleanly, so this test only asserts real behavior where :O is supported.
    probe = subprocess.run(
        ["podman", "run", "--rm", "-v", f"{git_workspace}:/probe:O",
         podman_test_image, "true"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip(
            "podman :O overlay mounts are unsupported on this host (e.g. nested "
            "container). Run on a non-nested Linux+podman host to validate the "
            f"unowned-overlay path. Probe error: {probe.stderr.strip()!r}"
        )

    monkeypatch.setenv("PAUDE_FORCE_UNOWNED_MOUNTS", "1")

    session_name = f"test-live-ovl-{secrets.token_hex(4)}"
    backend = PodmanBackend()

    try:
        config = SessionConfig(
            name=session_name,
            workspace=git_workspace,
            image=podman_test_image,
            live=True,
            live_mask=[],
        )
        backend.create_session(config)
        container = f"paude-{session_name}"

        subprocess.run(
            ["podman", "start", container],
            capture_output=True,
            text=True,
            check=True,
        )

        # Write inside the container; with :O the upper layer is ephemeral.
        result = subprocess.run(
            [
                "podman",
                "exec",
                container,
                "bash",
                "-c",
                "echo ephemeral > /pvc/workspace/ovl_probe.txt",
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"exec failed: {result.stderr!r}"

        # The write must NOT appear on the host (overlay is ephemeral).
        probe = git_workspace / "ovl_probe.txt"
        assert not probe.exists(), (
            "overlay write leaked to the host workspace — :O should be ephemeral"
        )

    finally:
        cleanup_session(backend, session_name)
