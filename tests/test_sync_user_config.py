"""Tests for host ~/.claude user-config copy-in decision logic.

Exercises BaseConfigSyncer._sync_user_config via a fake syncer subclass that
records _copy_file / _copy_dir requests instead of touching a container.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.shared import PAUDE_LABEL_CLAUDE_OAUTH, PAUDE_LABEL_SYNC_CONFIG
from paude.backends.sync_base import CONFIG_PATH, BaseConfigSyncer

USER_CONFIG_PATH = f"{CONFIG_PATH}/user-config"


class _RecordingSyncer(BaseConfigSyncer):
    """Fake syncer that records copy requests instead of executing them."""

    def __init__(self, *, sync_config: bool) -> None:
        self.sync_config = sync_config
        self.files: list[tuple[str, str]] = []
        self.dirs: list[tuple[str, str]] = []

    def _copy_file(self, local_path: str, container_path: str, *, context: str) -> bool:
        self.files.append((local_path, container_path))
        return True

    def _copy_dir(self, local_dir: str, container_path: str, *, context: str) -> bool:
        self.dirs.append((local_dir, container_path))
        return True

    def _ensure_dir(self, container_path: str, *, context: str) -> bool:
        return True


def _make_claude_home(home: Path) -> None:
    """Populate a fake ~/.claude with all syncable dirs and files."""
    claude = home / ".claude"
    claude.mkdir()
    for d in ("skills", "agents", "commands", "output-styles", "rules"):
        (claude / d).mkdir()
    (claude / "statusline-command.sh").write_text("#!/bin/sh\necho hi\n")
    (claude / "CLAUDE.md").write_text("# personal\n")
    (claude / "plugins").mkdir()
    (home / ".claude.json").write_text("{}")


class TestSyncUserConfigEnabled:
    def test_copies_all_dirs_and_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _make_claude_home(tmp_path)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_user_config(tmp_path, "claude")

        copied_dirs = {Path(local).name for local, _ in syncer.dirs}
        assert copied_dirs == {
            "skills",
            "agents",
            "commands",
            "output-styles",
            "rules",
            "plugins",
        }
        for _, container_path in syncer.dirs:
            assert container_path == USER_CONFIG_PATH

        copied_files = {Path(c).name for _, c in syncer.files}
        assert copied_files == {
            "statusline-command.sh",
            "CLAUDE.md",
            ".claude.json",
        }

    def test_skips_missing_dirs_and_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        claude = tmp_path / ".claude"
        claude.mkdir()
        (claude / "skills").mkdir()
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_user_config(tmp_path, "claude")

        assert {Path(local).name for local, _ in syncer.dirs} == {"skills"}
        assert syncer.files == []

    def test_noop_for_non_claude_agent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _make_claude_home(tmp_path)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_user_config(tmp_path, "gemini")

        assert syncer.dirs == []
        assert syncer.files == []


class TestSyncConfigThreading:
    def test_sessionconfig_defaults_off(self) -> None:
        from paude.backends.base import SessionConfig

        cfg = SessionConfig(name="x", workspace=Path("/tmp"), image="img")
        assert cfg.sync_config is False

    def test_backend_reads_sync_config_label(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        from paude.backends.podman import backend as backend_mod

        captured: dict[str, object] = {}

        class FakeSyncer:
            def __init__(
                self,
                engine: object,
                *,
                sync_config: bool = False,
                cloud_creds: bool = False,
                claude_oauth: bool = False,
            ) -> None:
                captured["sync_config"] = sync_config
                captured["claude_oauth"] = claude_oauth

            def sync(self, cname: str, agent_name: str) -> None:
                captured["synced"] = (cname, agent_name)

        monkeypatch.setattr(backend_mod, "ConfigSyncer", FakeSyncer, raising=False)
        # The import inside _sync_host_config is local; patch the source module.
        monkeypatch.setattr(
            "paude.backends.podman.sync.ConfigSyncer", FakeSyncer, raising=True
        )

        be = object.__new__(backend_mod.PodmanBackend)
        be._engine = MagicMock()
        be._get_session_labels = MagicMock(  # type: ignore[method-assign]
            return_value={PAUDE_LABEL_SYNC_CONFIG: "1", PAUDE_LABEL_CLAUDE_OAUTH: "1"}
        )

        be._sync_host_config("paude-x", "claude", session_name="x")

        assert captured["sync_config"] is True
        assert captured["claude_oauth"] is True
        assert captured["synced"] == ("paude-x", "claude")

    def test_backend_label_absent_means_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        from paude.backends.podman import backend as backend_mod

        captured: dict[str, object] = {}

        class FakeSyncer:
            def __init__(
                self,
                engine: object,
                *,
                sync_config: bool = False,
                cloud_creds: bool = False,
                claude_oauth: bool = False,
            ) -> None:
                captured["sync_config"] = sync_config
                captured["claude_oauth"] = claude_oauth

            def sync(self, cname: str, agent_name: str) -> None:
                pass

        monkeypatch.setattr(
            "paude.backends.podman.sync.ConfigSyncer", FakeSyncer, raising=True
        )

        be = object.__new__(backend_mod.PodmanBackend)
        be._engine = MagicMock()
        be._get_session_labels = MagicMock(return_value={})  # type: ignore[method-assign]

        be._sync_host_config("paude-x", "claude", session_name="x")

        assert captured["sync_config"] is False
        assert captured["claude_oauth"] is False


class TestSyncUserConfigDisabled:
    def test_disabled_copies_nothing_beyond_gitconfig(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _make_claude_home(tmp_path)
        (tmp_path / ".gitconfig").write_text("[user]\n")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_config_files("claude")

        assert syncer.dirs == []
        assert {Path(c).name for _, c in syncer.files} == {"gitconfig"}

    def test_enabled_via_config_files_includes_user_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _make_claude_home(tmp_path)
        (tmp_path / ".gitconfig").write_text("[user]\n")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_config_files("claude")

        assert {Path(local).name for local, _ in syncer.dirs} == {
            "skills",
            "agents",
            "commands",
            "output-styles",
            "rules",
            "plugins",
        }
        copied_files = {Path(c).name for _, c in syncer.files}
        assert "gitconfig" in copied_files
        assert ".claude.json" in copied_files
