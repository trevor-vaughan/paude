"""Tests for the Podman ConfigSyncer directory copy-in.

Verifies _build_deref_tar dereferences symlinks and skips dangling ones, and
that _copy_dir ensures the destination exists before extracting.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from paude.backends.podman.sync import ConfigSyncer, _build_deref_tar


def test_build_deref_tar_dereferences_and_skips_dangling(tmp_path: Path) -> None:
    src = tmp_path / "skills"
    src.mkdir()
    (src / "a.md").write_text("real file")
    (src / "link.md").symlink_to(src / "a.md")
    (src / "dangling.md").symlink_to(tmp_path / "missing")
    sub = src / "nested"
    sub.mkdir()
    (sub / "b.md").write_text("nested")

    archive = _build_deref_tar(str(src))

    with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
        members = {m.name: m for m in tf.getmembers()}

    assert "skills/a.md" in members
    assert "skills/nested/b.md" in members
    # Valid symlink dereferenced to a regular file.
    assert "skills/link.md" in members
    assert members["skills/link.md"].isfile()
    assert not members["skills/link.md"].issym()
    # Dangling symlink skipped entirely.
    assert "skills/dangling.md" not in members


def test_copy_dir_creates_destination_then_extracts(tmp_path: Path) -> None:
    src = tmp_path / "agents"
    src.mkdir()
    (src / "x.md").write_text("x")

    engine = MagicMock()
    engine.binary = "podman"
    engine.run.return_value = MagicMock(returncode=0, stderr="")

    syncer = ConfigSyncer(engine)
    syncer._target = "paude-test"

    captured: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input")
        return MagicMock(returncode=0, stderr=b"")

    with patch("paude.backends.podman.sync.subprocess.run", side_effect=fake_run):
        result = syncer._copy_dir(
            str(src), "/credentials/user-config", context="copy agents"
        )

    assert result is True
    # mkdir -p of the destination went through the engine before extract.
    mkdir_args = [c.args for c in engine.run.call_args_list]
    assert any(
        "mkdir" in a and "-p" in a and "/credentials/user-config" in a
        for a in mkdir_args
    )
    # The extract command targets the destination dir and reads from stdin.
    assert captured["cmd"][:2] == ["podman", "exec"]
    assert "-C" in captured["cmd"]
    assert "/credentials/user-config" in captured["cmd"]
    # Real tar bytes were piped in.
    with tarfile.open(fileobj=io.BytesIO(captured["input"])) as tf:
        assert "agents/x.md" in tf.getnames()


def test_copy_dir_returns_false_on_mkdir_failure(tmp_path: Path) -> None:
    src = tmp_path / "agents"
    src.mkdir()

    engine = MagicMock()
    engine.binary = "podman"
    engine.run.return_value = MagicMock(returncode=1, stderr="boom")

    syncer = ConfigSyncer(engine)
    syncer._target = "paude-test"

    result = syncer._copy_dir(
        str(src), "/credentials/user-config", context="copy agents"
    )
    assert result is False
