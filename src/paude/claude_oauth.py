"""Claude Code OAuth subscription-token passthrough (opt-in via --claude-oauth).

Claude Code authenticates a subscription with an OAuth token in
~/.claude/.credentials.json (rotating refresh token) plus account metadata in
~/.claude.json. In the new proxy-managed design the agent container receives
only a dummy credentials file (so the client library initialises without
error); the real token is passed to the proxy sidecar in Task 6. The metadata
file is copied so Claude considers the session logged in. podman + Linux +
claude agent only.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

# Proxy-managed placeholder tokens written into the agent container. The agent
# never sees a real token value; the proxy injects the real bearer token on
# outbound API requests and rewrites the agent's own refresh request in-flight.
_DUMMY_ACCESS_TOKEN = "sk-ant-oat01-paude-proxy-managed"  # noqa: S105
_DUMMY_REFRESH_TOKEN = "sk-ant-ort01-paude-proxy-managed"  # noqa: S105
# Far-future fallback expiry (year 2100) used only when the real expiry cannot
# be read from the host credentials file.
_DEFAULT_EXPIRES_AT = 4102444800000
_DEFAULT_SCOPES = ["user:inference", "user:profile"]
_DEFAULT_SUBSCRIPTION_TYPE = "max"


class ClaudeOAuthError(Exception):
    """Raised when --claude-oauth is requested but prerequisites are missing."""


def dummy_credentials_json(home: Path | None = None) -> str:
    """Build the placeholder credentials JSON written into the agent container.

    The agent uses this to initialise its OAuth client without hitting the
    network for a token; the proxy injects the real bearer token on every
    outbound API request. Only placeholder tokens are emitted — never any real
    token value.

    ``expiresAt`` (plus ``scopes`` and ``subscriptionType``) mirror the real
    host credentials so Claude Code decides to refresh natively at exactly the
    moment the real token rotates. If the host file is missing, unreadable,
    malformed, or lacks ``expiresAt``, far-future / default values are used.

    Args:
        home: Override home dir (testing). Defaults to Path.home().
    """
    expires_at = _DEFAULT_EXPIRES_AT
    scopes = _DEFAULT_SCOPES
    subscription_type = _DEFAULT_SUBSCRIPTION_TYPE
    try:
        oauth = json.loads(
            host_credentials_path(home).read_text()
        )["claudeAiOauth"]
        expires_at = oauth.get("expiresAt", _DEFAULT_EXPIRES_AT)
        scopes = oauth.get("scopes", _DEFAULT_SCOPES)
        subscription_type = oauth.get("subscriptionType", _DEFAULT_SUBSCRIPTION_TYPE)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Missing file, bad JSON, or wrong shape — fall back to defaults.
        pass

    return json.dumps(
        {
            "claudeAiOauth": {
                "accessToken": _DUMMY_ACCESS_TOKEN,
                "refreshToken": _DUMMY_REFRESH_TOKEN,
                "expiresAt": expires_at,
                "scopes": scopes,
                "subscriptionType": subscription_type,
            }
        }
    )


@dataclass(frozen=True)
class OAuthAssets:
    """Artifacts the backend applies for Claude OAuth subscription auth.

    ``host_credentials_path`` is the real host credential file; it is
    consumed by the proxy sidecar (Task 6) — it is NOT mounted into the
    agent container. The agent receives only ``dummy_credentials_json()``.
    """

    host_credentials_path: Path  # real host ~/.claude/.credentials.json
    claude_json_src: Path  # host ~/.claude.json to copy into the session


def host_credentials_path(home: Path | None = None) -> Path:
    """Return the expected host OAuth credentials path.

    Args:
        home: Override home dir (testing). Defaults to Path.home().
    """
    base = home if home is not None else Path.home()
    return base / ".claude" / ".credentials.json"


def oauth_mount_dir(home: Path | None = None) -> Path:
    """Dedicated directory that holds only the OAuth credentials file.

    This directory — not the single credentials file — is bind-mounted into the
    proxy so the injector's atomic temp-write + ``rename`` succeeds; renaming
    over a single-file bind mount fails with ``EBUSY``.

    When *home* is given (testing) the directory is derived from it so tests are
    hermetic. Otherwise ``XDG_CONFIG_HOME`` is honored, falling back to
    ``~/.config``.

    Args:
        home: Override home dir (testing). Defaults to XDG / Path.home().
    """
    if home is not None:
        config = home / ".config"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        config = Path(xdg) if xdg else Path.home() / ".config"
    return config / "paude" / "oauth"


def _replace_with_symlink(link_path: Path, target: Path) -> None:
    """Atomically (re)create *link_path* as an absolute symlink to *target*."""
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = link_path.with_name(link_path.name + ".paude-tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    os.symlink(os.path.abspath(target), tmp)
    os.replace(tmp, link_path)


def prepare_oauth_mount(home: Path | None = None) -> Path:
    """Lay out the dedicated OAuth mount directory and return it.

    Ensures the real Claude credential lives in :func:`oauth_mount_dir` (a
    least-privilege directory the proxy can bind-mount so its atomic
    temp-write + ``rename`` persistence works), while
    ``~/.claude/.credentials.json`` stays a symlink to it so the host's own
    Claude Code keeps reading/writing the same rotating token.

    Idempotent and self-healing: if the host path is a *regular* file (first
    run, or the host rewrote it via its own atomic write and clobbered the
    symlink), that file is treated as canonical — copied into the dedicated
    directory and the symlink re-established.

    Args:
        home: Override home dir (testing). Defaults to Path.home().

    Returns:
        The dedicated directory to bind-mount into the proxy.

    Raises:
        ClaudeOAuthError: when no host credential is available to mount.
    """
    base = home if home is not None else Path.home()
    host = base / ".claude" / ".credentials.json"
    mount_dir = oauth_mount_dir(home)
    # Dedicated relocation target. Named for the agent (vs. the opaque
    # ~/.claude/.credentials.json) since this dir is paude's own. The basename
    # must match proxy_runner.PROXY_ANTHROPIC_CREDS_PATH — the proxy reads this
    # same file through the directory bind mount.
    dedicated = mount_dir / "claude_credentials.json"

    mount_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(mount_dir, 0o700)

    host_is_symlink = host.is_symlink()
    points_at_dedicated = host_is_symlink and (
        os.path.realpath(host) == os.path.realpath(dedicated)
    )

    if points_at_dedicated:
        # Already laid out: the symlink points at the dedicated file, which is
        # canonical. No-op (idempotent re-run).
        pass
    elif host.is_file():
        # host is a regular file, OR a symlink to a real credential file
        # elsewhere (a pre-rename layout, or a user-managed symlink). Its
        # resolved content is canonical: copy it through into the dedicated file
        # (copyfile follows the symlink on read, and host does not resolve to
        # dedicated here, so this never copies a file onto itself) and repoint
        # host at the dedicated file.
        shutil.copyfile(host, dedicated)
        os.chmod(dedicated, 0o600)
        _replace_with_symlink(host, dedicated)
    elif dedicated.is_file():
        # host is missing or a dangling symlink, but the dedicated file already
        # exists — just (re-)establish the symlink (self-heal).
        _replace_with_symlink(host, dedicated)
    else:
        raise ClaudeOAuthError(
            "--claude-oauth requires Claude credentials at "
            f"{host}, but it was not found. Sign in to Claude Code on the "
            "host first (run `claude`)."
        )

    if not dedicated.is_file():
        raise ClaudeOAuthError(
            "--claude-oauth requires Claude credentials at "
            f"{host}, but it was not found. Sign in to Claude Code on the host "
            "first (run `claude`)."
        )
    os.chmod(dedicated, 0o600)
    return mount_dir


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
        host_credentials_path=creds,
        claude_json_src=claude_json,
    )
