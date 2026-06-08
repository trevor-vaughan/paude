"""Tests for git_checkpoint module using real git in temp dirs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from paude import git_checkpoint

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _init_repo_with_commit(path: Path) -> None:
    """Initialize a git repo at path and create one commit."""
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    dummy = path / "README"
    dummy.write_text("init")
    subprocess.run(
        ["git", "-C", str(path), "add", "README"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "commit", "-m", "init"],
        check=True,
        capture_output=True,
    )


# ---------------------------------------------------------------------------
# is_git_repo
# ---------------------------------------------------------------------------


def test_git_config_isolated_from_ambient_global() -> None:
    """Regression: the suite must not inherit the developer's global git config.

    These tests shell out to real ``git`` and create commits. A developer
    with ``commit.gpgsign = true`` (and no signing key in the test
    environment) would otherwise see every commit-based test fail with a
    signing error — a failure that depends on who runs the suite, not on
    the code. The autouse isolation fixture pins ``GIT_CONFIG_GLOBAL`` to
    an empty per-test file and skips the system config so signing is never
    inherited.
    """
    assert os.environ.get("GIT_CONFIG_GLOBAL"), (
        "GIT_CONFIG_GLOBAL must be set by the isolation fixture"
    )
    assert os.environ.get("GIT_CONFIG_NOSYSTEM") == "1", (
        "GIT_CONFIG_NOSYSTEM must be set so /etc/gitconfig is ignored"
    )
    for key in ("commit.gpgsign", "tag.gpgsign"):
        out = subprocess.run(
            ["git", "config", "--get", key],
            capture_output=True,
            text=True,
        )
        assert out.stdout.strip() != "true", (
            f"{key} leaked from ambient git config: {out.stdout!r}"
        )


def test_is_git_repo_true_in_initialized_repo(tmp_path: Path) -> None:
    """Returns True inside a git work tree."""
    _init_repo_with_commit(tmp_path)
    assert git_checkpoint.is_git_repo(tmp_path) is True


def test_is_git_repo_false_in_bare_dir(tmp_path: Path) -> None:
    """Returns False in a plain directory with no .git."""
    plain = tmp_path / "plain"
    plain.mkdir()
    assert git_checkpoint.is_git_repo(plain) is False


# ---------------------------------------------------------------------------
# git_init
# ---------------------------------------------------------------------------


def test_git_init_makes_directory_a_repo(tmp_path: Path) -> None:
    """git_init turns a plain directory into a git repository."""
    plain = tmp_path / "workspace"
    plain.mkdir()
    assert not git_checkpoint.is_git_repo(plain)
    git_checkpoint.git_init(plain)
    assert git_checkpoint.is_git_repo(plain)


def test_git_init_is_idempotent(tmp_path: Path) -> None:
    """Calling git_init on an existing repo does not raise."""
    _init_repo_with_commit(tmp_path)
    git_checkpoint.git_init(tmp_path)  # must not raise
    assert git_checkpoint.is_git_repo(tmp_path)


# ---------------------------------------------------------------------------
# has_head
# ---------------------------------------------------------------------------


def test_has_head_false_after_bare_init(tmp_path: Path) -> None:
    """Returns False right after git init with no commits."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    assert git_checkpoint.has_head(repo) is False


def test_has_head_true_after_commit(tmp_path: Path) -> None:
    """Returns True once a commit exists."""
    _init_repo_with_commit(tmp_path)
    assert git_checkpoint.has_head(tmp_path) is True


# ---------------------------------------------------------------------------
# create_checkpoint_tag
# ---------------------------------------------------------------------------


def test_create_checkpoint_tag_returns_none_when_no_head(tmp_path: Path) -> None:
    """Returns None when the repo has no commits (no HEAD)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    result = git_checkpoint.create_checkpoint_tag(repo, "mysession", "20260101-120000")
    assert result is None


def test_create_checkpoint_tag_with_name(tmp_path: Path) -> None:
    """Returns paude-checkpoint/<name>/<ts> and the tag appears in git tag -l."""
    _init_repo_with_commit(tmp_path)
    tag = git_checkpoint.create_checkpoint_tag(tmp_path, "mysession", "20260101-120000")
    assert tag == "paude-checkpoint/mysession/20260101-120000"
    listing = subprocess.run(
        ["git", "-C", str(tmp_path), "tag", "-l"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "paude-checkpoint/mysession/20260101-120000" in listing.stdout


def test_create_checkpoint_tag_without_name(tmp_path: Path) -> None:
    """Returns paude-checkpoint/<ts> when name is None."""
    _init_repo_with_commit(tmp_path)
    tag = git_checkpoint.create_checkpoint_tag(tmp_path, None, "20260101-130000")
    assert tag == "paude-checkpoint/20260101-130000"
    listing = subprocess.run(
        ["git", "-C", str(tmp_path), "tag", "-l"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "paude-checkpoint/20260101-130000" in listing.stdout


def test_create_checkpoint_tag_returns_none_on_collision(tmp_path: Path) -> None:
    """A duplicate tag (same name + timestamp) is tolerated: returns None, no raise.

    The timestamp has one-second granularity, so two live sessions with the same
    name created within the same second collide on the tag. That must not abort
    session creation.
    """
    _init_repo_with_commit(tmp_path)
    first = git_checkpoint.create_checkpoint_tag(tmp_path, "dup", "20260101-120000")
    assert first == "paude-checkpoint/dup/20260101-120000"
    second = git_checkpoint.create_checkpoint_tag(tmp_path, "dup", "20260101-120000")
    assert second is None


def test_create_checkpoint_tag_returns_none_on_invalid_refname(tmp_path: Path) -> None:
    """A session name with refname-illegal characters returns None, not a traceback."""
    _init_repo_with_commit(tmp_path)
    result = git_checkpoint.create_checkpoint_tag(
        tmp_path, "bad name~^:", "20260101-120000"
    )
    assert result is None
