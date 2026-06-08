"""Tests for nested-mode wiring in PodmanBackend.create_session."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.backends.podman.exceptions import NestedModeUnsupportedError
from paude.backends.shared import PAUDE_LABEL_NESTED


def _make_nested_backend(mock_runner: MagicMock) -> PodmanBackend:
    """Create a PodmanBackend wired up for create_session tests.

    Mirrors _make_live_backend in test_podman_live.py exactly.
    """
    backend = PodmanBackend()
    mock_runner.engine.binary = "podman"
    mock_runner.engine.is_podman = True
    mock_runner.engine.supports_multi_network_create = True
    mock_runner.engine.default_bridge_network = "podman"
    mock_runner.engine.is_remote = False
    mock_runner.engine.run.return_value = MagicMock(returncode=0, stdout="", stderr="")
    backend._runner = mock_runner
    backend._engine = mock_runner.engine

    mock_network = MagicMock()
    mock_network.get_network_gateway.return_value = "10.89.0.1"
    backend._network_manager = mock_network

    backend._volume_manager = MagicMock()

    from paude.backends.podman.proxy import PodmanProxyManager

    backend._proxy = PodmanProxyManager(mock_runner, mock_network)
    backend._proxy.distribute_ca_cert = MagicMock()  # type: ignore[method-assign]
    backend._proxy._redistribute_ca_if_needed = MagicMock()  # type: ignore[method-assign]
    backend._gather_proxy_credentials = MagicMock(return_value={})  # type: ignore[method-assign]
    backend._proxy.create_proxy = MagicMock(  # type: ignore[method-assign]
        return_value=("paude-net-test", "10.89.0.2")
    )
    backend._proxy.start_proxy = MagicMock()  # type: ignore[method-assign]
    return backend


class TestCreateSessionNestedModeWiring:
    """Verify that nested=True wires run_flags, env, userns/user, and label correctly."""

    def test_create_session_nested_adds_flags_env_label(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """nested=True adds device/cap run_flags, PAUDE_NESTED env, and NESTED label."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_nested_backend(mock_runner)

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr(
            "paude.backends.podman.backend.is_linux", lambda: True
        )

        config = SessionConfig(
            name="nested-session",
            workspace=Path("/ws"),
            image="paude:latest",
            nested=True,
            live=False,
        )
        session = backend.create_session(config)

        # Session object does not expose nested yet; just check create_container call
        _ = session

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs

        # userns must use the widened size=65536 form
        assert kwargs["userns"] == "keep-id:uid=1000,gid=1000,size=65536"
        assert kwargs["user"] == "1000:0"

        # run_flags must contain device and cap flags
        run_flags: list[str] = kwargs["run_flags"]
        assert "--device" in run_flags
        assert "/dev/fuse" in run_flags
        assert "--cap-add" in run_flags
        assert "SYS_ADMIN" in run_flags

        # Container label must be set
        labels: dict[str, str] = kwargs["labels"]
        assert labels.get(PAUDE_LABEL_NESTED) == "1"

        # Env passed to create_container must contain PAUDE_NESTED=1
        env: dict[str, str] = kwargs["env"]
        assert env.get("PAUDE_NESTED") == "1"

    def test_create_session_nested_on_docker_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """nested=True with docker backend raises NestedModeUnsupportedError (fail-fast)."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False
        mock_runner.engine.binary = "docker"

        backend = _make_nested_backend(mock_runner)
        backend._engine.binary = "docker"

        monkeypatch.setattr(
            "paude.backends.podman.backend.is_linux", lambda: True
        )

        config = SessionConfig(
            name="docker-nested",
            workspace=Path("/ws"),
            image="paude:latest",
            nested=True,
        )
        with pytest.raises(NestedModeUnsupportedError):
            backend.create_session(config)

        # Fail-fast: no resources created before precondition check
        backend._volume_manager.create_volume.assert_not_called()
        mock_runner.create_container.assert_not_called()
