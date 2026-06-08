"""Integration: --claude-oauth RW-mounts credentials + copies .claude.json."""
from __future__ import annotations

import json
import secrets
import subprocess

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.platform import is_linux

from .conftest import cleanup_session

pytestmark = [pytest.mark.integration, pytest.mark.podman]


def test_claude_oauth_credentials_mounted_rw(
    require_podman, require_test_image, tmp_path, podman_test_image, monkeypatch
):
    if not is_linux():
        pytest.skip("--claude-oauth requires Linux")
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {}}')
    (home / ".claude.json").write_text('{"oauthAccount": {}}')
    # Redirect only resolve_oauth_assets()'s home lookup, not $HOME itself:
    # clobbering $HOME relocates rootless podman's storage root and breaks
    # local image resolution. resolve_oauth_assets() calls Path.home().
    import paude.claude_oauth as claude_oauth

    monkeypatch.setattr(claude_oauth.Path, "home", staticmethod(lambda: home))

    ws = tmp_path / "ws"
    ws.mkdir()
    name = f"test-oauth-{secrets.token_hex(4)}"
    backend = PodmanBackend()
    try:
        backend.create_session(SessionConfig(
            name=name, workspace=ws, image=podman_test_image,
            agent="claude", claude_oauth=True,
        ))
        binds = subprocess.run(
            ["podman", "inspect", f"paude-{name}", "-f", "{{json .HostConfig.Binds}}"],
            capture_output=True, text=True, check=True,
        ).stdout
        cred = [b for b in json.loads(binds) if "/.claude/.credentials.json" in b]
        assert cred, f"credentials bind not found in {binds}"
        assert ":ro" not in cred[0], f"credentials mounted read-only: {cred[0]}"
    finally:
        cleanup_session(backend, name)
