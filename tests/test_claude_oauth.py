import pytest

from paude.claude_oauth import ClaudeOAuthError, OAuthAssets, resolve_oauth_assets
from paude.constants import CONTAINER_HOME


def test_resolve_oauth_assets_ok(tmp_path):
    claude = tmp_path / ".claude"
    claude.mkdir()
    (claude / ".credentials.json").write_text("{}")
    (tmp_path / ".claude.json").write_text("{}")
    a = resolve_oauth_assets(home=tmp_path)
    assert isinstance(a, OAuthAssets)
    assert a.credentials_mount == (
        f"{claude}/.credentials.json:{CONTAINER_HOME}/.claude/.credentials.json:z"
    )
    assert a.claude_json_src == tmp_path / ".claude.json"


def test_missing_credentials_raises(tmp_path):
    with pytest.raises(ClaudeOAuthError, match="credentials"):
        resolve_oauth_assets(home=tmp_path)
