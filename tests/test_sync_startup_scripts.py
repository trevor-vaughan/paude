"""Tests for startup-scripts copy-in decision logic.

Exercises BaseConfigSyncer._sync_startup_scripts via a fake syncer subclass
that records _copy_dir requests instead of touching a container.

Startup scripts live at ~/.config/paude/startup_scripts/ and are copied
UNCONDITIONALLY (independent of sync_config) whenever the directory exists.
Presence of the directory is the opt-in; absence is the default no-op.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paude.backends.sync_base import CONFIG_PATH, BaseConfigSyncer

STARTUP_SCRIPTS_DEST = f"{CONFIG_PATH}/startup-scripts"


class _RecordingSyncer(BaseConfigSyncer):
    """Fake syncer that records copy requests instead of executing them."""

    def __init__(self, *, sync_config: bool = False) -> None:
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


class TestSyncStartupScriptsPresent:
    def test_copies_startup_scripts_dir_when_present(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = tmp_path / ".config" / "paude" / "startup_scripts"
        scripts_dir.mkdir(parents=True)
        (scripts_dir / "10-setup.sh").write_text("#!/bin/bash\necho hi\n")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_startup_scripts(tmp_path)

        assert len(syncer.dirs) == 1
        local, dest = syncer.dirs[0]
        assert local == str(scripts_dir)
        assert dest == STARTUP_SCRIPTS_DEST

    def test_copies_regardless_of_sync_config_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = tmp_path / ".config" / "paude" / "startup_scripts"
        scripts_dir.mkdir(parents=True)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_startup_scripts(tmp_path)

        assert len(syncer.dirs) == 1

    def test_copies_regardless_of_sync_config_true(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = tmp_path / ".config" / "paude" / "startup_scripts"
        scripts_dir.mkdir(parents=True)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_startup_scripts(tmp_path)

        assert len(syncer.dirs) == 1


class TestSyncStartupScriptsAbsent:
    def test_noop_when_startup_scripts_dir_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # ~/.config/paude exists but startup_scripts subdir does not
        (tmp_path / ".config" / "paude").mkdir(parents=True)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_startup_scripts(tmp_path)

        assert syncer.dirs == []

    def test_noop_when_config_paude_dir_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_startup_scripts(tmp_path)

        assert syncer.dirs == []

    def test_noop_when_startup_scripts_is_a_file_not_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        paude_dir = tmp_path / ".config" / "paude"
        paude_dir.mkdir(parents=True)
        # Create a file where the directory would be
        (paude_dir / "startup_scripts").write_text("oops\n")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_startup_scripts(tmp_path)

        assert syncer.dirs == []


class TestSyncConfigFilesCallsStartupScripts:
    """_sync_config_files must call _sync_startup_scripts unconditionally."""

    def test_startup_scripts_copied_when_sync_config_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = tmp_path / ".config" / "paude" / "startup_scripts"
        scripts_dir.mkdir(parents=True)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_config_files("claude")

        copied_dests = [dest for _, dest in syncer.dirs]
        assert STARTUP_SCRIPTS_DEST in copied_dests

    def test_startup_scripts_copied_when_sync_config_true(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = tmp_path / ".config" / "paude" / "startup_scripts"
        scripts_dir.mkdir(parents=True)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=True)
        syncer._sync_config_files("claude")

        copied_dests = [dest for _, dest in syncer.dirs]
        assert STARTUP_SCRIPTS_DEST in copied_dests

    def test_startup_scripts_not_copied_when_dir_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

        syncer = _RecordingSyncer(sync_config=False)
        syncer._sync_config_files("claude")

        copied_dests = [dest for _, dest in syncer.dirs]
        assert STARTUP_SCRIPTS_DEST not in copied_dests
