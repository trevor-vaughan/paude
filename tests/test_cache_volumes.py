"""Tests for cache_volumes module (opt-in shared package-manager cache volumes)."""

from __future__ import annotations

from paude.cache_volumes import (
    CACHE_SPECS,
    build_cache_mounts,
    cache_volume_name,
)


class TestCacheVolumeName:
    def test_npm(self) -> None:
        assert cache_volume_name("npm") == "paude-cache-npm"

    def test_go(self) -> None:
        assert cache_volume_name("go") == "paude-cache-go"

    def test_arbitrary_tool(self) -> None:
        assert cache_volume_name("mytool") == "paude-cache-mytool"


class TestBuildCacheMounts:
    def test_contains_dash_v_entries(self) -> None:
        mounts = build_cache_mounts()
        assert "-v" in mounts

    def test_npm_entry_present(self) -> None:
        mounts = build_cache_mounts()
        assert "paude-cache-npm:/home/paude/.npm" in mounts

    def test_go_entry_present(self) -> None:
        mounts = build_cache_mounts()
        assert "paude-cache-go:/home/paude/go/pkg/mod" in mounts

    def test_two_entries_per_spec(self) -> None:
        """Each spec produces exactly ['-v', 'name:path'], so len == 2 * len(CACHE_SPECS)."""
        mounts = build_cache_mounts()
        assert len(mounts) == 2 * len(CACHE_SPECS)

    def test_all_specs_covered(self) -> None:
        """Every tool in CACHE_SPECS produces a mount."""
        mounts = build_cache_mounts()
        for tool, path in CACHE_SPECS.items():
            entry = f"paude-cache-{tool}:{path}"
            assert entry in mounts, f"Missing mount for {tool}: {entry}"

    def test_alternating_flag_and_volume(self) -> None:
        """Mounts alternate: -v, <spec>, -v, <spec>, ..."""
        mounts = build_cache_mounts()
        for i, val in enumerate(mounts):
            if i % 2 == 0:
                assert val == "-v", f"Expected '-v' at index {i}, got {val!r}"
            else:
                assert "paude-cache-" in val, (
                    f"Expected volume spec at index {i}, got {val!r}"
                )
