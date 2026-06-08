"""Tests for nested-mode (podman-in-podman) argument building and preconditions."""

from __future__ import annotations

import pytest

from paude.backends.podman.exceptions import NestedModeUnsupportedError
from paude.backends.podman.nested import (
    build_nested_run_flags,
    nested_preconditions,
    nested_userns,
)


def test_build_nested_run_flags_exact():
    assert build_nested_run_flags() == [
        "--device", "/dev/fuse",
        "--device", "/dev/net/tun",
        "--security-opt", "label=disable",
        "--security-opt", "unmask=ALL",
        "--cap-add", "SYS_ADMIN",
    ]


def test_nested_userns_includes_size():
    assert nested_userns(1000, 1000) == "keep-id:uid=1000,gid=1000,size=65536"


def test_nested_preconditions_ok_on_podman_linux():
    nested_preconditions(engine_binary="podman", linux=True)


def test_nested_preconditions_rejects_docker():
    with pytest.raises(NestedModeUnsupportedError, match="podman"):
        nested_preconditions(engine_binary="docker", linux=True)


def test_nested_preconditions_rejects_non_linux():
    with pytest.raises(NestedModeUnsupportedError, match="Linux"):
        nested_preconditions(engine_binary="podman", linux=False)


# ---------------------------------------------------------------------------
# SessionConfig.nested field
# ---------------------------------------------------------------------------


def test_sessionconfig_nested_defaults_off():
    from pathlib import Path

    from paude.backends.base import SessionConfig

    cfg = SessionConfig(name="x", workspace=Path("/tmp"), image="img")
    assert cfg.nested is False


# ---------------------------------------------------------------------------
# Session.nested read-back from container label
# ---------------------------------------------------------------------------


def test_session_nested_from_label_true():
    """Session.nested is True when PAUDE_LABEL_NESTED=="1" in container labels."""
    from pathlib import Path
    from unittest.mock import MagicMock

    from paude.backends.podman.helpers import build_session_from_container
    from paude.backends.shared import (
        PAUDE_LABEL_AGENT,
        PAUDE_LABEL_CREATED,
        PAUDE_LABEL_NESTED,
        PAUDE_LABEL_SESSION,
        PAUDE_LABEL_WORKSPACE,
        encode_path,
    )

    mock_runner = MagicMock()
    encoded_workspace = encode_path(Path("/home/user/project"), url_safe=True)
    container = {
        "Id": "abc123",
        "Labels": {
            "app": "paude",
            PAUDE_LABEL_SESSION: "my-session",
            PAUDE_LABEL_WORKSPACE: encoded_workspace,
            PAUDE_LABEL_CREATED: "2026-01-01T00:00:00+00:00",
            PAUDE_LABEL_AGENT: "claude",
            PAUDE_LABEL_NESTED: "1",
        },
        "State": "running",
    }
    mock_runner.container_exists.return_value = False

    session = build_session_from_container("my-session", container, mock_runner)

    assert session.nested is True


def test_session_nested_from_label_false_when_absent():
    """Session.nested is False when PAUDE_LABEL_NESTED is absent from container labels."""
    from pathlib import Path
    from unittest.mock import MagicMock

    from paude.backends.podman.helpers import build_session_from_container
    from paude.backends.shared import (
        PAUDE_LABEL_AGENT,
        PAUDE_LABEL_CREATED,
        PAUDE_LABEL_SESSION,
        PAUDE_LABEL_WORKSPACE,
        encode_path,
    )

    mock_runner = MagicMock()
    encoded_workspace = encode_path(Path("/home/user/project"), url_safe=True)
    container = {
        "Id": "abc123",
        "Labels": {
            "app": "paude",
            PAUDE_LABEL_SESSION: "my-session",
            PAUDE_LABEL_WORKSPACE: encoded_workspace,
            PAUDE_LABEL_CREATED: "2026-01-01T00:00:00+00:00",
            PAUDE_LABEL_AGENT: "claude",
        },
        "State": "running",
    }
    mock_runner.container_exists.return_value = False

    session = build_session_from_container("my-session", container, mock_runner)

    assert session.nested is False
