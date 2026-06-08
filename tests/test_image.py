"""Tests for container image management."""

from __future__ import annotations

import os
from unittest.mock import patch

from paude.config.models import PaudeConfig
from paude.container.engine import ContainerEngine
from paude.container.image import ImageManager, _detect_native_platform


class TestDetectNativePlatform:
    """Tests for _detect_native_platform()."""

    @patch("platform.machine", return_value="arm64")
    def test_arm64_mac(self, mock_machine: object) -> None:
        assert _detect_native_platform() == "linux/arm64"

    @patch("platform.machine", return_value="aarch64")
    def test_aarch64_linux(self, mock_machine: object) -> None:
        assert _detect_native_platform() == "linux/arm64"

    @patch("platform.machine", return_value="x86_64")
    def test_x86_64(self, mock_machine: object) -> None:
        assert _detect_native_platform() == "linux/amd64"

    @patch("platform.machine", return_value="AMD64")
    def test_case_insensitive(self, mock_machine: object) -> None:
        assert _detect_native_platform() == "linux/amd64"


class TestImageManagerPlatform:
    """Tests for ImageManager platform auto-detection."""

    @patch("paude.container.image._detect_native_platform", return_value="linux/arm64")
    def test_none_platform_auto_detects(self, mock_detect: object) -> None:
        mgr = ImageManager(platform=None)
        assert mgr.platform == "linux/arm64"

    def test_explicit_platform_used(self) -> None:
        mgr = ImageManager(platform="linux/amd64")
        assert mgr.platform == "linux/amd64"

    @patch("paude.container.image._detect_native_platform", return_value="linux/arm64")
    def test_default_platform_auto_detects(self, mock_detect: object) -> None:
        mgr = ImageManager()
        assert mgr.platform == "linux/arm64"


class TestResolveCustomBaseLocalhostQualification:
    """The locally-built user-base image is consumed by the combined build's
    ``FROM``. On podman a bare short name there can miss local storage and
    fall through to short-name registry resolution (prompt/404), so it must
    be referenced as ``localhost/...``. Docker treats ``localhost/`` as a
    registry host, so it must stay bare there.
    """

    def _config_with_dockerfile(self, tmp_path: object) -> PaudeConfig:
        from pathlib import Path

        dockerfile = Path(str(tmp_path)) / "Dockerfile"
        dockerfile.write_text("FROM quay.io/centos/centos:stream10\n")
        return PaudeConfig(dockerfile=dockerfile)

    def test_podman_qualifies_user_base_with_localhost(self, tmp_path: object) -> None:
        engine = ContainerEngine("podman")
        manager = ImageManager(script_dir=tmp_path, engine=engine)  # type: ignore[arg-type]
        config = self._config_with_dockerfile(tmp_path)
        with patch.object(manager, "build_image") as mock_build:
            base, using_default = manager._resolve_custom_base(config, "deadbeef")
        assert base == "localhost/paude-user-base:deadbeef"
        assert using_default is False
        # the intermediate image is built under the same localhost/ tag so the
        # FROM reference and the stored image name match.
        _df, tag, _ctx, _args = mock_build.call_args[0]
        assert tag == "localhost/paude-user-base:deadbeef"

    def test_docker_keeps_user_base_bare(self, tmp_path: object) -> None:
        engine = ContainerEngine("docker")
        manager = ImageManager(script_dir=tmp_path, engine=engine)  # type: ignore[arg-type]
        config = self._config_with_dockerfile(tmp_path)
        with patch.object(manager, "build_image") as mock_build:
            base, using_default = manager._resolve_custom_base(config, "deadbeef")
        assert base == "paude-user-base:deadbeef"
        _df, tag, _ctx, _args = mock_build.call_args[0]
        assert tag == "paude-user-base:deadbeef"


class TestLocalImageRefQualification:
    """paude-built local images (base, runtime, workspace, user-base) are
    referenced via FROM and podman create. On podman they must be
    localhost/-qualified so those references resolve from local storage
    instead of falling through to short-name registry resolution.
    """

    def test_local_image_ref_qualifies_on_podman(self) -> None:
        mgr = ImageManager(engine=ContainerEngine("podman"))
        assert mgr._local_image_ref("paude-runtime:abc") == "localhost/paude-runtime:abc"

    def test_local_image_ref_bare_on_docker(self) -> None:
        mgr = ImageManager(engine=ContainerEngine("docker"))
        assert mgr._local_image_ref("paude-runtime:abc") == "paude-runtime:abc"

    def test_base_image_dev_qualified_on_podman(self, tmp_path: object) -> None:
        engine = ContainerEngine("podman")
        with (
            patch.object(engine, "image_exists", return_value=True),
            patch.dict(os.environ, {"PAUDE_DEV": "1"}),
        ):
            mgr = ImageManager(
                script_dir=tmp_path,  # type: ignore[arg-type]
                engine=engine,
                platform="linux/amd64",
            )
            assert (
                mgr._ensure_base_image()
                == "localhost/paude-base-centos10:latest-amd64"
            )

    def test_runtime_image_qualified_on_podman(self, tmp_path: object) -> None:
        engine = ContainerEngine("podman")
        with patch.object(engine, "image_exists", return_value=True):
            mgr = ImageManager(
                script_dir=tmp_path,  # type: ignore[arg-type]
                engine=engine,
                platform="linux/amd64",
            )
            tag = mgr._ensure_runtime_image("localhost/paude-base-centos10:latest-amd64")
            assert tag.startswith("localhost/paude-runtime:")


class TestUpdateRuntimeImage:
    """Tests for the runtime-layer cache-bust rebuild path."""

    def _containers_dir(self, tmp_path: object) -> None:
        containers_dir = tmp_path / "containers" / "paude"  # type: ignore[operator]
        containers_dir.mkdir(parents=True)
        (containers_dir / "Dockerfile").write_text("FROM centos:stream10")
        (containers_dir / "entrypoint.sh").write_text("#!/bin/bash\nexec $@")
        (containers_dir / "entrypoint-session.sh").write_text("#!/bin/bash\nexec $@")

    def test_update_runtime_image_busts_cache_without_base_rebuild(
        self, tmp_path: object
    ) -> None:
        """update_runtime_image passes LLM_TOOL_UPDATE and reuses the base."""
        self._containers_dir(tmp_path)
        engine = ContainerEngine()

        with (
            patch.object(engine, "image_exists") as mock_exists,
            patch.object(engine, "run") as mock_run,
            patch.dict(os.environ, {"PAUDE_DEV": "1"}),
        ):
            # Base image already exists (no rebuild), runtime exists (cached).
            mock_exists.return_value = True

            manager = ImageManager(script_dir=tmp_path, engine=engine)  # type: ignore[arg-type]
            with patch.object(manager, "build_image") as mock_build:
                result = manager.update_runtime_image(cache_bust="123")

        # Base image is reused (no build call for it), runtime is forced.
        mock_build.assert_called_once()
        _df, tag, _ctx, build_args = mock_build.call_args[0]
        assert "paude-runtime:" in tag
        assert "paude-runtime:" in result
        assert build_args["LLM_TOOL_UPDATE"] == "123"
        # The base image was reused, not rebuilt: image_exists was consulted
        # for the base and engine.run was never used to build/pull it.
        mock_run.assert_not_called()

    def test_ensure_runtime_image_force_rebuild_ignores_cache(
        self, tmp_path: object
    ) -> None:
        """_ensure_runtime_image(force_rebuild=True) rebuilds even if cached."""
        self._containers_dir(tmp_path)
        engine = ContainerEngine()

        with (
            patch.object(engine, "image_exists") as mock_exists,
            patch.dict(os.environ, {"PAUDE_DEV": "1"}),
        ):
            mock_exists.return_value = True  # runtime tag exists

            manager = ImageManager(script_dir=tmp_path, engine=engine)  # type: ignore[arg-type]
            with patch.object(manager, "build_image") as mock_build:
                manager._ensure_runtime_image(
                    "base:tag", force_rebuild=True, cache_bust="x"
                )

        mock_build.assert_called_once()
        _df, _tag, _ctx, build_args = mock_build.call_args[0]
        assert build_args["LLM_TOOL_UPDATE"] == "x"

    def test_update_runtime_image_busts_cache_for_default_base_image_agent(
        self, tmp_path: object
    ) -> None:
        """For agents with their own base image, update must still bust the
        agent-install layer via LLM_TOOL_UPDATE — otherwise `paude update` is a
        silent no-op (the install layer is reused from the engine cache).
        """
        from paude.agents import get_agent

        self._containers_dir(tmp_path)
        agent = get_agent("openclaw")
        assert agent.config.default_base_image  # precondition for this path
        engine = ContainerEngine()

        with (
            patch.object(engine, "image_exists", return_value=True),
            patch.dict(os.environ, {"PAUDE_DEV": "1"}),
            patch("paude.container.image.resolve_entrypoint"),
            patch("paude.container.image.copy_entrypoints"),
        ):
            manager = ImageManager(script_dir=tmp_path, engine=engine, agent=agent)  # type: ignore[arg-type]
            with patch.object(manager, "build_image") as mock_build:
                result = manager.update_runtime_image(cache_bust="456")

        mock_build.assert_called_once()
        _df, tag, _ctx, build_args = mock_build.call_args[0]
        assert "paude-runtime:" in tag
        assert "paude-runtime:" in result
        assert build_args.get("LLM_TOOL_UPDATE") == "456"


class TestWorkspaceDockerfileCacheBust:
    """The default-base-image Dockerfile must carry the update cache-bust knob."""

    def test_workspace_dockerfile_has_cache_bust_before_agent_install(self) -> None:
        """generate_workspace_dockerfile emits ARG LLM_TOOL_UPDATE + a cache-bust
        RUN ahead of the agent install lines, so `paude update` can force a
        reinstall (mirrors the standard claude-layer path).
        """
        from paude.agents import get_agent
        from paude.config.dockerfile import generate_workspace_dockerfile
        from paude.config.models import PaudeConfig

        content = generate_workspace_dockerfile(PaudeConfig(), agent=get_agent("openclaw"))
        assert "ARG LLM_TOOL_UPDATE" in content
        bust_pos = content.index("LLM_TOOL_UPDATE")
        install_lines = get_agent("openclaw").dockerfile_install_lines("/home/paude")
        # The first agent-install line must appear after the cache-bust knob.
        first_install = next(ln for ln in install_lines if ln.strip())
        assert content.index(first_install) > bust_pos
