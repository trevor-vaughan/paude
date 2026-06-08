"""Tests for cloud credential file passthrough (--cloud-creds)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from paude.backends.sync_base import BaseConfigSyncer
from paude.credfiles import (
    CREDFILE_SPECS,
    CredFile,
    credfile_env_overrides,
    resolve_credfiles,
)

# ---------------------------------------------------------------------------
# resolve_credfiles
# ---------------------------------------------------------------------------


def test_resolve_picks_up_set_and_existing_files(tmp_path: Path) -> None:
    """Vars that are set and point to existing files are returned."""
    aws_creds = tmp_path / "credentials"
    aws_creds.write_text("[default]\naws_access_key_id = AKID\n")

    env = {"AWS_SHARED_CREDENTIALS_FILE": str(aws_creds)}
    result = resolve_credfiles(env)

    assert len(result) == 1
    cf = result[0]
    assert cf.env_var == "AWS_SHARED_CREDENTIALS_FILE"
    assert cf.host_path == aws_creds
    assert cf.container_path == CREDFILE_SPECS["AWS_SHARED_CREDENTIALS_FILE"]


def test_resolve_returns_multiple_matching_vars(tmp_path: Path) -> None:
    """Multiple vars that match all return CredFile entries."""
    aws_creds = tmp_path / "credentials"
    aws_creds.write_text("[default]")
    aws_config = tmp_path / "config"
    aws_config.write_text("[default]")
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("apiVersion: v1")

    env = {
        "AWS_SHARED_CREDENTIALS_FILE": str(aws_creds),
        "AWS_CONFIG_FILE": str(aws_config),
        "KUBECONFIG": str(kubeconfig),
    }
    result = resolve_credfiles(env)

    vars_found = {cf.env_var for cf in result}
    assert vars_found == {"AWS_SHARED_CREDENTIALS_FILE", "AWS_CONFIG_FILE", "KUBECONFIG"}


def test_resolve_skips_unset_vars(tmp_path: Path) -> None:
    """Vars not present in the environ are silently skipped."""
    result = resolve_credfiles({})
    assert result == []


def test_resolve_skips_missing_files(tmp_path: Path) -> None:
    """Vars set to non-existent paths are silently skipped."""
    env = {"AWS_SHARED_CREDENTIALS_FILE": str(tmp_path / "no-such-file")}
    result = resolve_credfiles(env)
    assert result == []


def test_resolve_skips_directory_paths(tmp_path: Path) -> None:
    """Vars pointing to directories (not files) are skipped."""
    d = tmp_path / "somedir"
    d.mkdir()
    env = {"AWS_SHARED_CREDENTIALS_FILE": str(d)}
    result = resolve_credfiles(env)
    assert result == []


def test_resolve_skips_multi_path_kubeconfig(tmp_path: Path) -> None:
    """KUBECONFIG with multiple colon-separated paths is skipped (not supported)."""
    k1 = tmp_path / "k1"
    k1.write_text("apiVersion: v1")
    k2 = tmp_path / "k2"
    k2.write_text("apiVersion: v1")
    env = {"KUBECONFIG": f"{k1}:{k2}"}
    result = resolve_credfiles(env)
    # None of the creds should be returned because the value contains a pathsep
    assert all(cf.env_var != "KUBECONFIG" for cf in result)


def test_resolve_handles_tilde_expansion(tmp_path: Path, monkeypatch) -> None:
    """Paths with ~ are expanded before the existence check."""
    creds = tmp_path / "aws-creds"
    creds.write_text("[default]")
    monkeypatch.setenv("HOME", str(tmp_path))
    env = {"AWS_SHARED_CREDENTIALS_FILE": "~/aws-creds"}
    result = resolve_credfiles(env)
    assert len(result) == 1
    assert result[0].host_path == creds


def test_resolve_uses_os_environ_when_no_env_passed(tmp_path: Path, monkeypatch) -> None:
    """When environ is not supplied, os.environ is used."""
    f = tmp_path / "config"
    f.write_text("[default]")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(f))
    result = resolve_credfiles()
    assert any(cf.env_var == "AWS_CONFIG_FILE" for cf in result)


# ---------------------------------------------------------------------------
# credfile_env_overrides
# ---------------------------------------------------------------------------


def test_credfile_env_overrides_maps_correctly(tmp_path: Path) -> None:
    """credfile_env_overrides returns var -> container_path mapping."""
    f = tmp_path / "creds"
    f.write_text("x")
    creds = [
        CredFile("AWS_SHARED_CREDENTIALS_FILE", f, "/credentials/aws-credentials"),
        CredFile("KUBECONFIG", f, "/credentials/kubeconfig"),
    ]
    overrides = credfile_env_overrides(creds)
    assert overrides == {
        "AWS_SHARED_CREDENTIALS_FILE": "/credentials/aws-credentials",
        "KUBECONFIG": "/credentials/kubeconfig",
    }


def test_credfile_env_overrides_empty_list() -> None:
    """Empty input returns empty dict."""
    assert credfile_env_overrides([]) == {}


# ---------------------------------------------------------------------------
# BaseConfigSyncer._sync_credfiles (via recording fake)
# ---------------------------------------------------------------------------


class RecordingSyncer(BaseConfigSyncer):
    """Minimal concrete syncer that records _copy_file calls.

    Extends BaseConfigSyncer so we can exercise its shared orchestration
    logic (_sync_config_files, _sync_credfiles) without a real container.
    """

    def __init__(
        self, *, cloud_creds: bool = False, claude_oauth: bool = False
    ) -> None:
        self.cloud_creds = cloud_creds
        self.claude_oauth = claude_oauth
        self.sync_config = False
        self._target = "paude-test"
        self.copies: list[tuple[str, str]] = []

    def _copy_file(self, local_path: str, container_path: str, *, context: str) -> bool:
        self.copies.append((local_path, container_path))
        return True

    def _copy_dir(self, local_dir: str, container_path: str, *, context: str) -> bool:
        return True

    def _ensure_dir(self, container_path: str, *, context: str) -> bool:
        return True


def test_sync_credfiles_copies_resolved_files(tmp_path: Path) -> None:
    """_sync_credfiles copies each resolved CredFile into the container."""
    creds_file = tmp_path / "credentials"
    creds_file.write_text("[default]")

    fake_cred = CredFile(
        "AWS_SHARED_CREDENTIALS_FILE",
        creds_file,
        "/credentials/aws-credentials",
    )

    syncer = RecordingSyncer(cloud_creds=True)
    with patch("paude.backends.sync_base.resolve_credfiles", return_value=[fake_cred]):
        syncer._sync_credfiles()

    assert (str(creds_file), "/credentials/aws-credentials") in syncer.copies


def test_sync_credfiles_noop_when_disabled(tmp_path: Path) -> None:
    """_sync_credfiles does nothing when cloud_creds is False."""
    creds_file = tmp_path / "credentials"
    creds_file.write_text("[default]")

    fake_cred = CredFile(
        "AWS_SHARED_CREDENTIALS_FILE",
        creds_file,
        "/credentials/aws-credentials",
    )

    syncer = RecordingSyncer(cloud_creds=False)
    with patch("paude.backends.sync_base.resolve_credfiles", return_value=[fake_cred]):
        syncer._sync_credfiles()

    assert syncer.copies == []


def test_sync_config_files_calls_sync_credfiles_when_enabled(tmp_path: Path) -> None:
    """_sync_config_files invokes _sync_credfiles when cloud_creds is set."""
    creds_file = tmp_path / "credentials"
    creds_file.write_text("[default]")
    fake_cred = CredFile(
        "AWS_CONFIG_FILE",
        creds_file,
        "/credentials/aws-config",
    )

    syncer = RecordingSyncer(cloud_creds=True)
    with (
        patch("paude.backends.sync_base.resolve_credfiles", return_value=[fake_cred]),
        patch("paude.backends.sync_base.Path.home", return_value=tmp_path),
    ):
        syncer._sync_config_files("claude")

    assert (str(creds_file), "/credentials/aws-config") in syncer.copies


def test_sync_config_files_skips_credfiles_when_disabled(tmp_path: Path) -> None:
    """_sync_config_files does not copy credfiles when cloud_creds is False."""
    creds_file = tmp_path / "credentials"
    creds_file.write_text("[default]")
    fake_cred = CredFile(
        "AWS_CONFIG_FILE",
        creds_file,
        "/credentials/aws-config",
    )

    syncer = RecordingSyncer(cloud_creds=False)
    with (
        patch("paude.backends.sync_base.resolve_credfiles", return_value=[fake_cred]),
        patch("paude.backends.sync_base.Path.home", return_value=tmp_path),
    ):
        syncer._sync_config_files("claude")

    assert syncer.copies == []


# ---------------------------------------------------------------------------
# BaseConfigSyncer._sync_claude_oauth (via recording fake)
# ---------------------------------------------------------------------------


def _make_oauth_home(home: Path) -> Path:
    """Populate a fake home with ~/.claude/.credentials.json and ~/.claude.json.

    Returns the host ~/.claude.json path (the file _sync_claude_oauth copies).
    """
    (home / ".claude").mkdir()
    (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {}}')
    claude_json = home / ".claude.json"
    claude_json.write_text('{"oauthAccount": {}}')
    return claude_json


def test_sync_claude_oauth_copies_claude_json(tmp_path: Path) -> None:
    """_sync_claude_oauth copies the dummy credentials and ~/.claude.json."""
    claude_json = _make_oauth_home(tmp_path)

    syncer = RecordingSyncer(claude_oauth=True)
    with patch("paude.claude_oauth.Path.home", return_value=tmp_path):
        syncer._sync_claude_oauth()

    # Real account metadata is copied for login state.
    assert (str(claude_json), "/home/paude/.claude.json") in syncer.copies
    # Dummy credentials (placeholder for proxy) are written to the agent container.
    container_paths = [c for _, c in syncer.copies]
    assert "/home/paude/.claude/.credentials.json" in container_paths


def test_sync_claude_oauth_noop_when_disabled(tmp_path: Path) -> None:
    """_sync_claude_oauth does nothing when claude_oauth is False."""
    _make_oauth_home(tmp_path)

    syncer = RecordingSyncer(claude_oauth=False)
    with patch("paude.claude_oauth.Path.home", return_value=tmp_path):
        syncer._sync_claude_oauth()

    assert syncer.copies == []


def test_sync_claude_oauth_noop_when_assets_unresolvable(tmp_path: Path) -> None:
    """_sync_claude_oauth swallows ClaudeOAuthError (missing credentials)."""
    # No ~/.claude/.credentials.json: resolve_oauth_assets raises, handled as no-op.
    syncer = RecordingSyncer(claude_oauth=True)
    with patch("paude.claude_oauth.Path.home", return_value=tmp_path):
        syncer._sync_claude_oauth()

    assert syncer.copies == []


def test_sync_claude_oauth_skips_when_claude_json_absent(tmp_path: Path) -> None:
    """_sync_claude_oauth still writes dummy credentials when ~/.claude.json is absent.

    The dummy placeholder is written unconditionally so the proxy design works
    even when the host has no ~/.claude.json metadata file. The metadata copy
    is skipped (conditional on presence).
    """
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text("{}")
    # No ~/.claude.json on the host.

    syncer = RecordingSyncer(claude_oauth=True)
    with patch("paude.claude_oauth.Path.home", return_value=tmp_path):
        syncer._sync_claude_oauth()

    # Dummy credentials are always written to the agent container.
    container_paths = [c for _, c in syncer.copies]
    assert "/home/paude/.claude/.credentials.json" in container_paths
    # Account metadata is skipped when absent on host.
    assert "/home/paude/.claude.json" not in container_paths


def test_sync_config_files_calls_sync_claude_oauth_when_enabled(tmp_path: Path) -> None:
    """_sync_config_files invokes _sync_claude_oauth when claude_oauth is set."""
    claude_json = _make_oauth_home(tmp_path)

    syncer = RecordingSyncer(claude_oauth=True)
    with (
        patch("paude.backends.sync_base.Path.home", return_value=tmp_path),
        patch("paude.claude_oauth.Path.home", return_value=tmp_path),
    ):
        syncer._sync_config_files("claude")

    assert (str(claude_json), "/home/paude/.claude.json") in syncer.copies
