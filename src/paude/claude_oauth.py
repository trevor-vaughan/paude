"""Claude Code OAuth subscription-token passthrough (opt-in via --claude-oauth).

Claude Code authenticates a subscription with an OAuth token in
~/.claude/.credentials.json (rotating refresh token) plus account metadata in
~/.claude.json. The credentials file is bind-mounted RW so token refreshes write
back to the host; the metadata file is copied. podman + Linux + claude agent only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from paude.constants import CONTAINER_HOME


class ClaudeOAuthError(Exception):
    """Raised when --claude-oauth is requested but prerequisites are missing."""


@dataclass(frozen=True)
class OAuthAssets:
    """Artifacts the backend applies for Claude OAuth subscription auth."""

    # "host:container:z" RW bind-mount spec (no :ro). The container image must
    # already provide /home/paude/.claude/ for this file bind-mount to land
    # correctly; the paude image creates that directory at build time.
    credentials_mount: str
    claude_json_src: Path  # host ~/.claude.json to copy into the session


def resolve_oauth_assets(home: Path | None = None) -> OAuthAssets:
    """Resolve the host OAuth assets, or raise ClaudeOAuthError if unavailable.

    Args:
        home: Override home dir (testing). Defaults to Path.home().
    """
    base = home if home is not None else Path.home()
    creds = base / ".claude" / ".credentials.json"
    if not creds.is_file():
        raise ClaudeOAuthError(
            f"--claude-oauth requires Claude credentials at {creds}, but it was "
            "not found. Sign in to Claude Code on the host first (run `claude`)."
        )
    claude_json = base / ".claude.json"
    return OAuthAssets(
        credentials_mount=(
            f"{creds}:{CONTAINER_HOME}/.claude/.credentials.json:z"
        ),
        claude_json_src=claude_json,
    )
