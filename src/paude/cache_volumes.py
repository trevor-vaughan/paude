"""Persistent package-manager cache volumes (opt-in via --cache)."""

from __future__ import annotations

from paude.constants import CONTAINER_HOME

# tool -> container cache directory (well-known defaults). Shared across sessions.
CACHE_SPECS: dict[str, str] = {
    "npm": f"{CONTAINER_HOME}/.npm",
    "pip": f"{CONTAINER_HOME}/.cache/pip",
    "uv": f"{CONTAINER_HOME}/.cache/uv",
    "cargo": f"{CONTAINER_HOME}/.cargo/registry",
    "go": f"{CONTAINER_HOME}/go/pkg/mod",
    "gradle": f"{CONTAINER_HOME}/.gradle/caches",
    "maven": f"{CONTAINER_HOME}/.m2/repository",
    "bundler": f"{CONTAINER_HOME}/.bundle",
    "bun": f"{CONTAINER_HOME}/.bun/install/cache",
}

CACHE_VOLUME_PREFIX = "paude-cache-"


def cache_volume_name(tool: str) -> str:
    """Shared (cross-session) volume name for a tool cache."""
    return f"{CACHE_VOLUME_PREFIX}{tool}"


def build_cache_mounts() -> list[str]:
    """Build `-v paude-cache-<tool>:<path>` args for all cache specs (stable order)."""
    mounts: list[str] = []
    for tool, path in CACHE_SPECS.items():
        mounts.extend(["-v", f"{cache_volume_name(tool)}:{path}"])
    return mounts
