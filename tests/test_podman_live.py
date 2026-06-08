"""Tests for live-mount wiring in PodmanBackend.create_session."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.backends.podman.live import LiveModeUnsupportedError
from paude.backends.shared import PAUDE_LABEL_LIVE


def _make_live_backend(mock_runner: MagicMock) -> PodmanBackend:
    """Create a PodmanBackend wired up for create_session tests.

    Mirrors the fixture approach from test_podman_session.py:
    - Injects mock runner, network manager, and volume manager.
    - Stubs out proxy credential gathering and proxy creation so tests
      that don't exercise proxy behaviour don't need proxy_image.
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


class TestCreateSessionLiveModeWiring:
    """Verify that live=True wires bind mount, userns, user, and label correctly."""

    def test_create_session_live_adds_bind_mask_and_userns(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """live=True adds workspace bind, named-volume mask, userns, user, and LIVE label."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_live_backend(mock_runner)

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr(
            "paude.backends.podman.backend.is_linux", lambda: True
        )

        config = SessionConfig(
            name="live-session",
            workspace=Path("/ws"),
            image="paude:latest",
            live=True,
            live_mask=["node_modules"],
            live_mask_force=True,
        )
        session = backend.create_session(config)

        assert session.live is True

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs

        assert kwargs["userns"] == "keep-id:uid=1000,gid=1000"
        assert kwargs["user"] == "1000:0"

        mounts: list[str] = kwargs["mounts"]
        assert "/ws:/pvc/workspace:z" in mounts
        # Named-volume mask: paude-mask-<session>-workspace-<dir>:<target>:z
        mask_mount = "paude-mask-live-session-workspace-node_modules:/pvc/workspace/node_modules:z"
        assert mask_mount in mounts

        labels: dict[str, str] = kwargs["labels"]
        assert labels.get(PAUDE_LABEL_LIVE) == "1"

    def test_create_session_nonlive_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """live=False (default) leaves userns/user None and adds no workspace bind."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_live_backend(mock_runner)

        # is_linux should not even be called, but patch defensively
        monkeypatch.setattr(
            "paude.backends.podman.backend.is_linux", lambda: True
        )

        config = SessionConfig(
            name="normal-session",
            workspace=Path("/ws"),
            image="paude:latest",
            live=False,
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs

        assert kwargs["userns"] is None
        assert kwargs["user"] is None

        mounts: list[str] = kwargs["mounts"]
        assert not any("/pvc/workspace" in m and "ws" in m for m in mounts), (
            "Non-live session must not bind-mount the host workspace"
        )

        labels: dict[str, str] = kwargs["labels"]
        assert PAUDE_LABEL_LIVE not in labels

    def test_create_session_live_on_docker_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """live=True with docker backend raises LiveModeUnsupportedError (fail-fast)."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False
        # Simulate a docker engine
        mock_runner.engine.binary = "docker"

        backend = _make_live_backend(mock_runner)
        # Override engine.binary on the backend itself too
        backend._engine.binary = "docker"

        monkeypatch.setattr(
            "paude.backends.podman.backend.is_linux", lambda: True
        )

        config = SessionConfig(
            name="docker-live",
            workspace=Path("/ws"),
            image="paude:latest",
            live=True,
        )
        with pytest.raises(LiveModeUnsupportedError):
            backend.create_session(config)

        # Fail-fast: no resources created — neither the volume (hardest to undo)
        # nor the container.
        backend._volume_manager.create_volume.assert_not_called()
        mock_runner.create_container.assert_not_called()
