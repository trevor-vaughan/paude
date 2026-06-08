import json
import os

import pytest

from paude.claude_oauth import (
    ClaudeOAuthError,
    OAuthAssets,
    dummy_credentials_json,
    host_credentials_path,
    resolve_oauth_assets,
)


def _write_real_creds(home, expires_at=4102444800000):
    claude = home / ".claude"
    claude.mkdir(exist_ok=True)
    (claude / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": "sk-ant-oat01-REAL",
                    "refreshToken": "sk-ant-ort01-REAL",
                    "expiresAt": expires_at,
                }
            }
        )
    )


def test_dummy_credentials_json_is_valid_json(tmp_path):
    _write_real_creds(tmp_path)
    data = json.loads(dummy_credentials_json(home=tmp_path))
    assert "claudeAiOauth" in data


def test_dummy_credentials_json_access_token_prefix(tmp_path):
    _write_real_creds(tmp_path)
    data = json.loads(dummy_credentials_json(home=tmp_path))
    token = data["claudeAiOauth"]["accessToken"]
    assert token.startswith("sk-ant-oat01-")


def test_dummy_credentials_json_has_required_fields(tmp_path):
    _write_real_creds(tmp_path)
    data = json.loads(dummy_credentials_json(home=tmp_path))
    oauth = data["claudeAiOauth"]
    assert "refreshToken" in oauth
    assert "expiresAt" in oauth
    assert "scopes" in oauth
    assert "subscriptionType" in oauth


def test_dummy_credentials_mirror_real_expiry(tmp_path, monkeypatch):
    import paude.claude_oauth as co

    home = tmp_path
    (home / ".claude").mkdir()
    real_exp = 1780000000000
    (home / ".claude" / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": "sk-ant-oat01-REAL",
                    "refreshToken": "sk-ant-ort01-REAL",
                    "expiresAt": real_exp,
                }
            }
        )
    )
    monkeypatch.setattr(co.Path, "home", staticmethod(lambda: home))
    dummy = json.loads(co.dummy_credentials_json())
    assert dummy["claudeAiOauth"]["expiresAt"] == real_exp
    assert dummy["claudeAiOauth"]["accessToken"].endswith("paude-proxy-managed")
    assert "REAL" not in co.dummy_credentials_json()


@pytest.mark.parametrize("bad_oauth", [5, None, "x", [1, 2]])
def test_dummy_credentials_tolerates_non_dict_oauth(tmp_path, bad_oauth):
    claude = tmp_path / ".claude"
    claude.mkdir()
    (claude / ".credentials.json").write_text(
        json.dumps({"claudeAiOauth": bad_oauth})
    )
    out = dummy_credentials_json(home=tmp_path)  # must not raise
    data = json.loads(out)
    assert data["claudeAiOauth"]["expiresAt"] == 4102444800000
    assert data["claudeAiOauth"]["accessToken"].endswith("paude-proxy-managed")


def test_resolve_oauth_assets_ok(tmp_path):
    claude = tmp_path / ".claude"
    claude.mkdir()
    (claude / ".credentials.json").write_text("{}")
    (tmp_path / ".claude.json").write_text("{}")
    a = resolve_oauth_assets(home=tmp_path)
    assert isinstance(a, OAuthAssets)
    # No real-credential agent mount: credentials_mount must NOT be present.
    assert not hasattr(a, "credentials_mount")
    assert a.claude_json_src == tmp_path / ".claude.json"
    assert a.host_credentials_path == claude / ".credentials.json"


def test_host_credentials_path_helper(tmp_path):
    creds = tmp_path / ".claude" / ".credentials.json"
    creds.parent.mkdir(parents=True)
    creds.write_text("{}")
    path = host_credentials_path(home=tmp_path)
    assert path == creds


def test_missing_credentials_raises(tmp_path):
    with pytest.raises(ClaudeOAuthError, match="credentials"):
        resolve_oauth_assets(home=tmp_path)


# ---------------------------------------------------------------------------
# Task 1: oauth_mount_dir()
# ---------------------------------------------------------------------------


def test_oauth_mount_dir_defaults_to_home_config(tmp_path):
    from paude.claude_oauth import oauth_mount_dir
    assert oauth_mount_dir(home=tmp_path) == tmp_path / ".config" / "paude" / "oauth"


def test_oauth_mount_dir_honors_xdg_when_no_home_override(tmp_path, monkeypatch):
    from paude.claude_oauth import oauth_mount_dir
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert oauth_mount_dir() == tmp_path / "xdg" / "paude" / "oauth"


# ---------------------------------------------------------------------------
# Task 2: prepare_oauth_mount() + _replace_with_symlink
# ---------------------------------------------------------------------------


def _read(p):
    import json as _json
    from pathlib import Path as _Path
    return _json.loads(_Path(p).read_text())


def test_prepare_oauth_mount_relocates_and_symlinks(tmp_path):
    from paude.claude_oauth import oauth_mount_dir, prepare_oauth_mount
    _write_real_creds(tmp_path)
    host = tmp_path / ".claude" / ".credentials.json"
    mount = prepare_oauth_mount(home=tmp_path)
    dedicated = oauth_mount_dir(home=tmp_path) / "claude_credentials.json"
    assert mount == oauth_mount_dir(home=tmp_path)
    assert host.is_symlink()
    assert os.path.realpath(host) == os.path.realpath(dedicated)
    assert _read(host)["claudeAiOauth"]["accessToken"] == "sk-ant-oat01-REAL"
    assert (os.stat(dedicated).st_mode & 0o777) == 0o600


def test_prepare_oauth_mount_idempotent(tmp_path):
    from paude.claude_oauth import prepare_oauth_mount
    _write_real_creds(tmp_path)
    first = prepare_oauth_mount(home=tmp_path)
    second = prepare_oauth_mount(home=tmp_path)
    host = tmp_path / ".claude" / ".credentials.json"
    assert first == second
    assert host.is_symlink()
    assert _read(host)["claudeAiOauth"]["refreshToken"] == "sk-ant-ort01-REAL"


def test_prepare_oauth_mount_self_heals_clobbered_symlink(tmp_path):
    from paude.claude_oauth import oauth_mount_dir, prepare_oauth_mount
    _write_real_creds(tmp_path)
    prepare_oauth_mount(home=tmp_path)
    host = tmp_path / ".claude" / ".credentials.json"
    host.unlink()
    host.write_text(
        '{"claudeAiOauth":{"accessToken":"sk-ant-oat01-FRESH",'
        '"refreshToken":"sk-ant-ort01-FRESH","expiresAt":4102444800000}}'
    )
    prepare_oauth_mount(home=tmp_path)
    dedicated = oauth_mount_dir(home=tmp_path) / "claude_credentials.json"
    assert host.is_symlink()
    assert _read(dedicated)["claudeAiOauth"]["accessToken"] == "sk-ant-oat01-FRESH"


def test_prepare_oauth_mount_raises_when_no_creds(tmp_path):
    from paude.claude_oauth import ClaudeOAuthError, prepare_oauth_mount
    (tmp_path / ".claude").mkdir()
    with pytest.raises(ClaudeOAuthError, match="credentials"):
        prepare_oauth_mount(home=tmp_path)


def test_prepare_oauth_mount_repoints_stray_symlink(tmp_path):
    from paude.claude_oauth import oauth_mount_dir, prepare_oauth_mount
    _write_real_creds(tmp_path)
    prepare_oauth_mount(home=tmp_path)  # establishes dedicated + symlink
    host = tmp_path / ".claude" / ".credentials.json"
    dedicated = oauth_mount_dir(home=tmp_path) / "claude_credentials.json"
    # Simulate the host path becoming a symlink to a stray/dangling target:
    host.unlink()
    os.symlink(tmp_path / "nonexistent-elsewhere.json", host)
    assert host.is_symlink()
    assert not host.exists()  # dangling

    prepare_oauth_mount(home=tmp_path)  # must repoint to dedicated

    assert host.is_symlink()
    assert os.path.realpath(host) == os.path.realpath(dedicated)
    assert _read(host)["claudeAiOauth"]["accessToken"] == "sk-ant-oat01-REAL"


def test_prepare_oauth_mount_migrates_symlinked_host_to_dedicated(tmp_path):
    """If ~/.claude/.credentials.json is ALREADY a symlink to a real creds file
    elsewhere (and the dedicated file doesn't exist yet), relocate that content
    into the dedicated file and repoint the symlink — don't treat it as 'not
    found'."""
    from paude.claude_oauth import oauth_mount_dir, prepare_oauth_mount

    external = tmp_path / "elsewhere" / "creds.json"
    external.parent.mkdir(parents=True)
    external.write_text(
        '{"claudeAiOauth":{"accessToken":"sk-ant-oat01-LINKED",'
        '"refreshToken":"sk-ant-ort01-LINKED","expiresAt":4102444800000}}'
    )
    claude = tmp_path / ".claude"
    claude.mkdir()
    host = claude / ".credentials.json"
    os.symlink(external, host)
    dedicated = oauth_mount_dir(home=tmp_path) / "claude_credentials.json"
    assert not dedicated.exists()

    prepare_oauth_mount(home=tmp_path)

    assert host.is_symlink()
    assert os.path.realpath(host) == os.path.realpath(dedicated)
    assert _read(dedicated)["claudeAiOauth"]["accessToken"] == "sk-ant-oat01-LINKED"
    assert (os.stat(dedicated).st_mode & 0o777) == 0o600


def test_prepare_oauth_mount_migrates_pre_rename_symlink(tmp_path):
    """Pre-rename layout: the host is symlinked to the OLD oauth/.credentials.json
    name. The renamed code migrates that content into claude_credentials.json and
    repoints, instead of erroring."""
    from paude.claude_oauth import oauth_mount_dir, prepare_oauth_mount

    mount = oauth_mount_dir(home=tmp_path)
    mount.mkdir(parents=True)
    old = mount / ".credentials.json"  # pre-rename dedicated name
    old.write_text(
        '{"claudeAiOauth":{"accessToken":"sk-ant-oat01-OLD",'
        '"refreshToken":"sk-ant-ort01-OLD","expiresAt":4102444800000}}'
    )
    claude = tmp_path / ".claude"
    claude.mkdir()
    host = claude / ".credentials.json"
    os.symlink(old, host)
    new = mount / "claude_credentials.json"
    assert not new.exists()

    prepare_oauth_mount(home=tmp_path)

    assert host.is_symlink()
    assert os.path.realpath(host) == os.path.realpath(new)
    assert _read(new)["claudeAiOauth"]["accessToken"] == "sk-ant-oat01-OLD"


def test_prepare_oauth_mount_dir_is_0700(tmp_path):
    from paude.claude_oauth import prepare_oauth_mount
    _write_real_creds(tmp_path)
    mount = prepare_oauth_mount(home=tmp_path)
    assert (os.stat(mount).st_mode & 0o777) == 0o700
