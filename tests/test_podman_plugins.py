"""Tests for plugin wiring in PodmanBackend.create_session and SessionConfig.

Verifies that ``config.plugins`` becomes the comma-joined ``PAUDE_PLUGINS``
container env, mirroring how ``PAUDE_NESTED`` is set, and that the default
(no plugins) leaves the env unset.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend


def _make_backend(mock_runner: MagicMock) -> PodmanBackend:
    """Create a PodmanBackend wired up for create_session tests.

    Mirrors _make_nested_backend in test_podman_nested.py.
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


def test_sessionconfig_plugins_defaults_empty() -> None:
    """SessionConfig.plugins defaults to an empty list."""
    cfg = SessionConfig(name="x", workspace=Path("/tmp"), image="img")
    assert cfg.plugins == []


class TestCreateSessionPluginsWiring:
    def test_plugins_set_paude_plugins_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """config.plugins becomes comma-joined PAUDE_PLUGINS container env."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False
        backend = _make_backend(mock_runner)

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr("paude.backends.podman.backend.is_linux", lambda: True)

        config = SessionConfig(
            name="plugin-session",
            workspace=Path("/ws"),
            image="paude:latest",
            plugins=["org/tool", "other"],
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        env: dict[str, str] = mock_runner.create_container.call_args.kwargs["env"]
        assert env.get("PAUDE_PLUGINS") == "org/tool,other"

    def test_no_plugins_leaves_env_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without plugins, PAUDE_PLUGINS is not set in the container env."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False
        backend = _make_backend(mock_runner)

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr("paude.backends.podman.backend.is_linux", lambda: True)

        config = SessionConfig(
            name="plain-session",
            workspace=Path("/ws"),
            image="paude:latest",
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        env: dict[str, str] = mock_runner.create_container.call_args.kwargs["env"]
        assert "PAUDE_PLUGINS" not in env
