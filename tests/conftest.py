"""Pytest fixtures for paude tests."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_config(request, tmp_path, monkeypatch):
    """Redirect XDG_CONFIG_HOME and cwd to temp dirs for every test.

    Prevents tests from reading or writing the real
    ~/.config/paude/ (sessions registry, user defaults, etc.)
    and from picking up workspace config files (paude.json,
    .devcontainer.json) via detect_config().

    Skipped for integration tests which need real container engine
    config (e.g. podman network definitions).
    """
    if "integration" not in str(request.fspath):
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
        monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _isolate_git_config(tmp_path, monkeypatch):
    """Isolate every test's git invocations from the developer's git config.

    Many tests shell out to real ``git`` (init, commit, tag). Without
    isolation they inherit ambient settings from ``~/.gitconfig`` and
    ``/etc/gitconfig`` — most damagingly ``commit.gpgsign``/``tag.gpgsign``
    or an ``init.templateDir`` hook, which make ``git commit``/``git tag``
    fail in an environment with no signing key. That turns a green suite
    red based purely on who runs it.

    Point git at an empty per-test global config, skip the system config,
    and supply a deterministic identity so git operations are reproducible
    everywhere. Unlike the XDG/cwd isolation above, this is safe for
    integration tests too: git config does not affect the container engine,
    and those tests create real workspace repos that should be just as
    hermetic.
    """
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig-global"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Paude Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@paude.test")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Paude Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@paude.test")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")


@pytest.fixture
def temp_workspace(tmp_path):
    """Create a temporary workspace directory."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace
