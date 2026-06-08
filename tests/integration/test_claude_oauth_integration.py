"""Integration: --claude-oauth mounts real creds into the PROXY, not the agent."""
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


def test_claude_oauth_creds_mounted_into_proxy_not_agent(
    require_podman,
    require_test_image,
    require_proxy_image,
    tmp_path,
    podman_test_image,
    podman_proxy_image,
    monkeypatch,
):
    if not is_linux():
        pytest.skip("--claude-oauth requires Linux")
    import paude.claude_oauth as co
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / ".credentials.json").write_text(
        '{"claudeAiOauth":{"accessToken":"sk-ant-oat01-REAL","refreshToken":"sk-ant-ort01-REAL","expiresAt":4102444800000}}'
    )
    (home / ".claude.json").write_text('{"oauthAccount":{}}')
    monkeypatch.setattr(co.Path, "home", staticmethod(lambda: home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))

    ws = tmp_path / "ws"
    ws.mkdir()
    name = f"test-oauth-{secrets.token_hex(4)}"
    backend = PodmanBackend()
    try:
        backend.create_session(SessionConfig(
            name=name, workspace=ws, image=podman_test_image,
            agent="claude", claude_oauth=True,
            proxy_image=podman_proxy_image,
        ))
        # proxy has the creds bind + env
        pbinds = subprocess.run(["podman", "inspect", f"paude-proxy-{name}", "-f", "{{json .HostConfig.Binds}}"],
            capture_output=True, text=True, check=True).stdout
        from paude.claude_oauth import oauth_mount_dir
        dedicated_dir = oauth_mount_dir(home=home)
        binds = json.loads(pbinds)
        assert any(b.startswith(f"{dedicated_dir}:/data/anthropic") for b in binds), pbinds
        host_link = home / ".claude" / ".credentials.json"
        assert host_link.is_symlink()
        assert host_link.resolve() == (dedicated_dir / "claude_credentials.json").resolve()
        penv = subprocess.run(["podman", "inspect", f"paude-proxy-{name}", "-f", "{{json .Config.Env}}"],
            capture_output=True, text=True, check=True).stdout
        assert "ANTHROPIC_OAUTH_CREDS_FILE=/data/anthropic/claude_credentials.json" in penv
        # agent does NOT have the real token
        abinds = subprocess.run(["podman", "inspect", f"paude-{name}", "-f", "{{json .HostConfig.Binds}}"],
            capture_output=True, text=True, check=True).stdout
        assert "/.claude/.credentials.json" not in (abinds or ""), f"agent has a creds bind: {abinds}"
        # agent DOES receive the dummy credential (written by _sync_host_config at
        # start time via podman cp, before the agent process is launched).
        # start_session_no_attach triggers the full startup sequence including sync;
        # the agent process may fail (no API key) but sync runs first.
        cname = f"paude-{name}"
        backend.start_session_no_attach(name)
        exec_result = subprocess.run(
            ["podman", "exec", cname, "cat", "/home/paude/.claude/.credentials.json"],
            capture_output=True, text=True, check=False,
        )
        assert exec_result.returncode == 0, (
            f"could not read dummy creds from agent container: {exec_result.stderr}"
        )
        assert "paude-proxy-managed" in exec_result.stdout, (
            f"dummy creds not found in agent container creds file: {exec_result.stdout!r}"
        )
        # End-to-end rotation through the dir mount. The proxy persists a
        # refreshed token with an atomic temp-write + rename inside
        # /data/anthropic. Renaming over a single-file bind mount fails with
        # EBUSY (the original bug); renaming inside a bind-mounted *directory*
        # succeeds. Drive that exact rename in the running proxy container and
        # confirm it lands on the host dedicated file and reads back through the
        # host ~/.claude symlink.
        rotated = (
            '{"claudeAiOauth":{"accessToken":"sk-ant-oat01-ROTATED",'
            '"refreshToken":"sk-ant-ort01-ROTATED","expiresAt":4102444800000}}'
        )
        rot = subprocess.run(
            [
                "podman", "exec", "-e", f"ROTATED={rotated}",
                f"paude-proxy-{name}", "sh", "-c",
                "printf '%s' \"$ROTATED\" > /data/anthropic/claude_credentials.json.tmp && "
                "mv /data/anthropic/claude_credentials.json.tmp "
                "/data/anthropic/claude_credentials.json",
            ],
            capture_output=True, text=True, check=False,
        )
        assert rot.returncode == 0, (
            f"atomic rename inside proxy /data/anthropic failed "
            f"(EBUSY regression?): {rot.stderr}"
        )
        dedicated_file = dedicated_dir / "claude_credentials.json"
        assert json.loads(dedicated_file.read_text()) == json.loads(rotated), (
            "host dedicated creds file did not reflect the proxy-side rotation"
        )
        assert json.loads(host_link.read_text()) == json.loads(rotated), (
            "host ~/.claude symlink did not read through to the rotated creds"
        )
        assert not (dedicated_dir / "claude_credentials.json.tmp").exists(), (
            "orphan claude_credentials.json.tmp left behind — rename did not consume it"
        )
    finally:
        cleanup_session(backend, name)
