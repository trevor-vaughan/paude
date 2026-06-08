"""Base configuration synchronization for containers.

Shared orchestration logic for copying host config files into
/credentials/ so the entrypoint's setup_credentials() processes them.
Subclasses provide transport-specific implementations (podman cp, oc cp/rsync).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from paude.credfiles import resolve_credfiles

CONFIG_PATH = "/credentials"

# Staging area under CONFIG_PATH for host ~/.claude customizations copied in
# via --sync-config. The container entrypoint restores these into ~/.claude.
USER_CONFIG_PATH = f"{CONFIG_PATH}/user-config"

# Staging area for startup scripts. Copied unconditionally when the host dir
# ~/.config/paude/startup_scripts/ exists; presence is the opt-in.
STARTUP_SCRIPTS_PATH = f"{CONFIG_PATH}/startup-scripts"

# ~/.claude config dir name that gates user-config sync. Only claude-family
# agents (AgentConfig.config_dir_name == ".claude") use this layout.
CLAUDE_CONFIG_DIR = ".claude"

# Directories under ~/.claude copied verbatim (with symlink dereferencing).
# "plugins" carries the user's installed claude plugins (cache trees plus
# installed_plugins.json / known_marketplaces.json); the entrypoint plugin lib
# restores it as the highest-precedence plugin tier.
_USER_CONFIG_DIRS = (
    "skills",
    "agents",
    "commands",
    "output-styles",
    "rules",
    "plugins",
)

# Files copied individually. statusline-command.sh and CLAUDE.md live inside
# ~/.claude/; the config file (.claude.json) lives next to it in $HOME.
_USER_CONFIG_FILES = ("statusline-command.sh", "CLAUDE.md")


def _agent_uses_claude_config(agent_name: str) -> bool:
    """Return True if the agent stores config under ~/.claude.

    Gates user-config sync to claude-family agents only. Falls back to False
    when the agent cannot be resolved (e.g. unknown name) rather than raising.
    """
    from paude.agents import get_agent

    try:
        agent = get_agent(agent_name)
    except Exception:
        return False
    return agent.config.config_dir_name == CLAUDE_CONFIG_DIR


class BaseConfigSyncer(ABC):
    """Base class for syncing host configuration into containers.

    Provides shared decision logic for which files to sync.
    Subclasses implement transport-specific copy and exec methods.

    Subclasses store ``_target`` (container/pod name) as instance state
    set at the start of each public sync call. This is not thread-safe;
    each syncer instance should be used from a single thread at a time.

    Subclasses expose ``sync_config`` (bool) controlling whether host
    ~/.claude customizations are mirrored into the container. Default off.
    """

    sync_config: bool = False
    cloud_creds: bool = False
    claude_oauth: bool = False

    # -- abstract transport methods ----------------------------------------

    @abstractmethod
    def _copy_file(self, local_path: str, container_path: str, *, context: str) -> bool:
        """Copy a single file into the container. Returns True on success."""

    @abstractmethod
    def _copy_dir(self, local_dir: str, container_path: str, *, context: str) -> bool:
        """Copy a directory tree into the container directory ``container_path``.

        Dereferences symlinks; dangling symlinks are skipped, not fatal.
        Returns True on success.
        """

    @abstractmethod
    def _ensure_dir(self, container_path: str, *, context: str) -> bool:
        """Create ``container_path`` (and parents) in the container.

        Needed before copying individual files into a subdirectory, since the
        engine's file copy does not create missing parent directories.
        Returns True on success.
        """

    # -- shared orchestration ----------------------------------------------

    def _sync_config_files(self, agent_name: str) -> None:
        """Sync config files common to all backends.

        Copies gitconfig to the container. When ``sync_config`` is enabled and
        the agent uses ~/.claude, also mirrors host ~/.claude customizations.
        Startup scripts are copied unconditionally whenever the host dir
        ~/.config/paude/startup_scripts/ exists (presence is the opt-in).
        Subclasses call this from their public sync methods, wrapping
        with backend-specific prepare and finalize steps.
        """
        home = Path.home()
        self._sync_gitconfig(home)
        if self.sync_config:
            self._sync_user_config(home, agent_name)
        self._sync_startup_scripts(home)
        self._sync_credfiles()
        self._sync_claude_oauth()

    # -- shared step implementations ---------------------------------------

    def _sync_gitconfig(self, home: Path) -> None:
        """Sync ~/.gitconfig."""
        gitconfig = home / ".gitconfig"
        if gitconfig.is_file():
            self._copy_file(
                str(gitconfig),
                f"{CONFIG_PATH}/gitconfig",
                context="copy gitconfig",
            )

    def _sync_user_config(self, home: Path, agent_name: str) -> None:
        """Mirror host ~/.claude customizations into ``USER_CONFIG_PATH``.

        Copies user-level extension directories (skills, agents, commands,
        output-styles, rules) with symlink dereferencing, plus the personal
        CLAUDE.md, statusline-command.sh, and ~/.claude.json. Each is copied
        only if present on the host. No-op for agents that do not use
        ~/.claude (config_dir_name != ".claude").

        Files are copied (not bind-mounted) so the container cannot mutate
        the host's configuration.
        """
        if not _agent_uses_claude_config(agent_name):
            return

        claude_dir = home / CLAUDE_CONFIG_DIR

        # Ensure the staging directory exists before copying files into it;
        # the engine's file copy does not create missing parents.
        self._ensure_dir(USER_CONFIG_PATH, context="create user-config dir")

        for name in _USER_CONFIG_DIRS:
            src = claude_dir / name
            if src.is_dir():
                self._copy_dir(
                    str(src),
                    USER_CONFIG_PATH,
                    context=f"copy ~/.claude/{name}",
                )

        for name in _USER_CONFIG_FILES:
            src = claude_dir / name
            if src.is_file():
                self._copy_file(
                    str(src),
                    f"{USER_CONFIG_PATH}/{name}",
                    context=f"copy ~/.claude/{name}",
                )

        claude_json = home / ".claude.json"
        if claude_json.is_file():
            self._copy_file(
                str(claude_json),
                f"{USER_CONFIG_PATH}/.claude.json",
                context="copy ~/.claude.json",
            )

    def _sync_credfiles(self) -> None:
        """Copy cloud credential files into the container when opt-in is active.

        For each resolved CredFile (env var set + host file exists), copies the
        host file to its fixed path under /credentials/. No-op when cloud_creds
        is False or when no credential files are found.
        """
        if not self.cloud_creds:
            return
        for cred in resolve_credfiles():
            self._copy_file(
                str(cred.host_path),
                cred.container_path,
                context=f"copy {cred.env_var} credential file",
            )

    def _sync_claude_oauth(self) -> None:
        """Sync OAuth assets into the agent container.

        No-op unless claude_oauth is set. Two actions:

        1. Write ``dummy_credentials_json()`` to a temp file and copy it into
           ``<CONTAINER_HOME>/.claude/.credentials.json`` so the Claude client
           library initialises without a network round-trip. The real token
           never reaches the agent container; the proxy sidecar injects it.
        2. Copy the real ``~/.claude.json`` account-metadata file so Claude
           considers the session logged in.
        """
        if not self.claude_oauth:
            return
        import tempfile

        from paude.claude_oauth import (
            ClaudeOAuthError,
            dummy_credentials_json,
            resolve_oauth_assets,
        )
        from paude.constants import CONTAINER_HOME

        try:
            assets = resolve_oauth_assets()
        except ClaudeOAuthError:
            return

        # Ensure the destination directory exists inside the container before
        # copying the individual credentials file into it.
        self._ensure_dir(
            f"{CONTAINER_HOME}/.claude",
            context="create ~/.claude dir (claude-oauth)",
        )

        # Write the dummy credentials to a temp file and copy it in.
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as tmp:
            tmp.write(dummy_credentials_json())
            tmp_path = tmp.name
        try:
            self._copy_file(
                tmp_path,
                f"{CONTAINER_HOME}/.claude/.credentials.json",
                context="write dummy credentials (claude-oauth)",
            )
        finally:
            import os

            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        # Copy account-metadata file so Claude considers the session logged in.
        if assets.claude_json_src.is_file():
            self._copy_file(
                str(assets.claude_json_src),
                f"{CONTAINER_HOME}/.claude.json",
                context="copy ~/.claude.json (claude-oauth)",
            )

    def _sync_startup_scripts(self, home: Path) -> None:
        """Copy host ~/.config/paude/startup_scripts/ into ``STARTUP_SCRIPTS_PATH``.

        Runs unconditionally — presence of the directory is the opt-in.
        No-op when the directory does not exist or is not a directory.
        """
        scripts_dir = home / ".config" / "paude" / "startup_scripts"
        if not scripts_dir.is_dir():
            return
        self._copy_dir(
            str(scripts_dir),
            STARTUP_SCRIPTS_PATH,
            context="copy ~/.config/paude/startup_scripts",
        )
