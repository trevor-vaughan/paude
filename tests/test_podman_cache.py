"""Tests for cache volume wiring in PodmanBackend.create_session."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from paude.backends.base import SessionConfig
from paude.backends.podman import PodmanBackend
from paude.cache_volumes import CACHE_SPECS, cache_volume_name


def _make_cache_backend(mock_runner: MagicMock) -> PodmanBackend:
    """Create a PodmanBackend wired for create_session / delete_session tests.

    Mirrors _make_live_backend from test_podman_live.py.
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


class TestCreateSessionCacheMounts:
    """Verify cache=True wires shared volumes into create_container mounts."""

    def test_create_session_cache_adds_mounts_and_ensures_volumes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """cache=True: create_container gets cache mounts; missing volumes are created."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_cache_backend(mock_runner)
        # All cache volumes are missing
        backend._volume_manager.volume_exists.return_value = False

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr("paude.backends.podman.backend.is_linux", lambda: True)

        config = SessionConfig(
            name="cache-session",
            workspace=Path("/ws"),
            image="paude:latest",
            cache=True,
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs
        mounts: list[str] = kwargs["mounts"]

        # npm cache mount must be present
        assert "paude-cache-npm:/home/paude/.npm" in mounts

        # create_volume must have been called for each cache tool
        create_volume_calls = [
            str(c) for c in backend._volume_manager.create_volume.call_args_list
        ]
        for tool in CACHE_SPECS:
            cvol = cache_volume_name(tool)
            assert any(cvol in s for s in create_volume_calls), (
                f"create_volume not called for {cvol}"
            )

    def test_create_session_cache_reuses_existing_volume(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """cache=True: existing cache volumes are NOT re-created, but mounts still added."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_cache_backend(mock_runner)
        # All volumes (session workspace + cache) already exist
        backend._volume_manager.volume_exists.return_value = True

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr("paude.backends.podman.backend.is_linux", lambda: True)

        config = SessionConfig(
            name="reuse-session",
            workspace=Path("/ws"),
            image="paude:latest",
            cache=True,
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs
        mounts: list[str] = kwargs["mounts"]

        # Mounts still present even though volumes already existed
        assert "paude-cache-npm:/home/paude/.npm" in mounts

        # create_volume must NOT have been called for any named cache tool volume
        known_cache_vols = {cache_volume_name(t) for t in CACHE_SPECS}
        for c in backend._volume_manager.create_volume.call_args_list:
            vol_name = c.args[0] if c.args else c.kwargs.get("name", "")
            assert vol_name not in known_cache_vols, (
                f"create_volume should not be called for existing cache vol {vol_name}"
            )

    def test_create_session_no_cache_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """cache=False (default): no paude-cache- mounts added (regression guard)."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = False

        backend = _make_cache_backend(mock_runner)

        monkeypatch.setattr(os, "getuid", lambda: 1000)
        monkeypatch.setattr(os, "getgid", lambda: 1000)
        monkeypatch.setattr("paude.backends.podman.backend.is_linux", lambda: True)

        config = SessionConfig(
            name="no-cache-session",
            workspace=Path("/ws"),
            image="paude:latest",
            cache=False,
        )
        backend.create_session(config)

        mock_runner.create_container.assert_called_once()
        kwargs = mock_runner.create_container.call_args.kwargs
        mounts: list[str] = kwargs["mounts"]

        assert not any("paude-cache-" in m for m in mounts), (
            "Default (cache=False) must not inject any paude-cache- mounts"
        )


class TestDeleteSessionKeepsCacheVolumes:
    """Verify that delete_session never removes shared cache volumes."""

    def test_delete_session_keeps_cache_volumes(self) -> None:
        """delete_session removes only the session workspace volume, not cache volumes."""
        mock_runner = MagicMock()
        mock_runner.container_exists.return_value = True
        mock_runner.container_running.return_value = False

        backend = _make_cache_backend(mock_runner)
        # volume_exists: workspace volume exists, CA volume does not
        backend._volume_manager.volume_exists.side_effect = (
            lambda name: not name.startswith("paude-ca-")
        )

        backend.delete_session("my-session", confirm=True)

        # Collect all names passed to remove_volume / remove_volume_verified
        removed: list[str] = []
        for c in backend._volume_manager.remove_volume.call_args_list:
            removed.append(c.args[0] if c.args else c.kwargs.get("name", ""))
        for c in backend._volume_manager.remove_volume_verified.call_args_list:
            removed.append(c.args[0] if c.args else c.kwargs.get("name", ""))

        for name in removed:
            assert not name.startswith("paude-cache-"), (
                f"delete_session must not remove cache volume {name}"
            )
