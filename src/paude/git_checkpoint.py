"""Git checkpoint protection for live-mount sessions."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def is_git_repo(path: Path) -> bool:
    """True if ``path`` is inside a git work tree."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def git_init(path: Path) -> None:
    """Initialize a git repository at ``path`` (no-op if already one)."""
    subprocess.run(
        ["git", "-C", str(path), "init"],
        capture_output=True,
        text=True,
        check=True,
    )


def has_head(path: Path) -> bool:
    """True if the repo at ``path`` has a resolvable HEAD (at least one commit)."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def create_checkpoint_tag(path: Path, name: str | None, timestamp: str) -> str | None:
    """Create a lightweight checkpoint tag on HEAD; return the tag name or None.

    Tag form: ``paude-checkpoint/<name>/<timestamp>`` (``paude-checkpoint/<timestamp>``
    when ``name`` is None). Returns None when the repo has no HEAD (no commits yet).
    """
    if not has_head(path):
        return None
    tag = (
        f"paude-checkpoint/{name}/{timestamp}"
        if name
        else f"paude-checkpoint/{timestamp}"
    )
    # Tagging can fail for reasons that must not abort session creation: the tag
    # already exists (two same-named live sessions within the one-second
    # timestamp granularity) or the session name contains refname-illegal
    # characters. Treat those like the no-HEAD case — warn and skip the
    # checkpoint rather than crash.
    result = subprocess.run(
        ["git", "-C", str(path), "tag", tag, "HEAD"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(
            f"Warning: could not create checkpoint tag {tag!r}: "
            f"{result.stderr.strip()}",
            file=sys.stderr,
        )
        return None
    return tag
