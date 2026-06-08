"""Integration test: entrypoint config/startup/plugin libs against the real image.

Exercises the container-side shell libraries (added by the config-copy-in,
plugin, and startup-script features) directly: it stages a fake ``/credentials``
(tmpfs), sources each lib, calls its function, and asserts the resulting
container state. This validates the shell logic end-to-end without needing a
full agent session.

Run via:
  make test-podman
  uv run pytest tests/integration/test_entrypoint_libs.py -v
"""

from __future__ import annotations

import subprocess
import textwrap

import pytest

from paude.platform import is_linux

pytestmark = [pytest.mark.integration, pytest.mark.podman]


def _run_in_image(image: str, script: str) -> subprocess.CompletedProcess[str]:
    """Run a bash script in the image as root with a writable /credentials tmpfs."""
    return subprocess.run(
        [
            "podman", "run", "--rm",
            "--entrypoint", "/bin/bash",
            "--user", "0:0",
            "--tmpfs", "/credentials",
            image,
            "-c", script,
        ],
        capture_output=True,
        text=True,
    )


def test_entrypoint_libs_restore_startup_and_plugins(
    require_podman: None,
    require_test_image: None,
    podman_test_image: str,
) -> None:
    """userconfig restore, startup-scripts runner, and plugins no-op all work."""
    if not is_linux():
        pytest.skip("entrypoint lib test requires Linux")

    script = textwrap.dedent(
        """
        set -e
        export HOME=/home/paude AGENT_CONFIG_DIR=.claude AGENT_CONFIG_FILE=.claude.json
        mkdir -p /credentials/user-config/skills /credentials/startup-scripts "$HOME/.claude"
        echo myskill > /credentials/user-config/skills/myskill.md
        echo '# instructions' > /credentials/user-config/CLAUDE.md
        printf '#!/bin/bash\\necho s\\n' > /credentials/user-config/statusline-command.sh
        echo '{}' > "$HOME/.claude/settings.json"
        printf '#!/bin/bash\\ntouch /tmp/startup_ran\\n' > /credentials/startup-scripts/10-t.sh
        chmod +x /credentials/startup-scripts/10-t.sh

        source /usr/local/bin/entrypoint-lib-userconfig.sh
        restore_user_config >/dev/null 2>&1
        source /usr/local/bin/entrypoint-lib-startup-scripts.sh
        run_startup_scripts >/dev/null 2>&1
        source /usr/local/bin/entrypoint-lib-plugins.sh
        setup_plugins >/dev/null 2>&1

        # Emit RESULT lines for assertions.
        [ -f "$HOME/.claude/skills/myskill.md" ] && echo RESULT skills=ok || echo RESULT skills=missing
        [ -f "$HOME/.claude/CLAUDE.md" ] && echo RESULT claudemd=ok || echo RESULT claudemd=missing
        grep -q statusLine "$HOME/.claude/settings.json" \
            && echo RESULT statusline=ok || echo RESULT statusline=missing
        [ -f /tmp/startup_ran ] && echo RESULT startup=ok || echo RESULT startup=missing
        echo RESULT plugins_noop_exit=ok
        """
    )
    result = _run_in_image(podman_test_image, script)
    out = result.stdout

    assert "RESULT skills=ok" in out, f"skills not restored: {out!r} {result.stderr!r}"
    assert "RESULT claudemd=ok" in out, f"CLAUDE.md not restored: {out!r}"
    assert "RESULT statusline=ok" in out, f"statusline not wired: {out!r}"
    assert "RESULT startup=ok" in out, f"startup script did not run: {out!r}"
    assert "RESULT plugins_noop_exit=ok" in out, f"plugins setup errored: {result.stderr!r}"


def test_startup_scripts_run_from_nested_sync_layout(
    require_podman: None,
    require_test_image: None,
    podman_test_image: str,
) -> None:
    """Regression for DEFECT-2: the config sync roots its copy at the source
    dir's basename, so host ~/.config/paude/startup_scripts/ lands at
    /credentials/startup-scripts/startup_scripts/ — one level below where the
    runner used to look (-maxdepth 1). The runner must find scripts at that
    real layout, run them in order, and warn-but-continue on a failure.
    """
    if not is_linux():
        pytest.skip("entrypoint lib test requires Linux")

    script = textwrap.dedent(
        """
        set -e
        # Mirror the real sync layout: scripts nested under startup_scripts/.
        mkdir -p /credentials/startup-scripts/startup_scripts
        d=/credentials/startup-scripts/startup_scripts
        printf '#!/bin/bash\\ntouch /tmp/n10\\n' > "$d/10-a.sh"
        printf '#!/bin/bash\\nexit 4\\n'          > "$d/20-fail.sh"
        printf '#!/bin/bash\\ntouch /tmp/n30\\n' > "$d/30-c.sh"
        chmod +x "$d"/*.sh

        source /usr/local/bin/entrypoint-lib-startup-scripts.sh
        run_startup_scripts >/dev/null 2>&1

        [ -f /tmp/n10 ] && echo RESULT first=ok || echo RESULT first=missing
        # 30 running proves a non-zero 20-fail.sh warned but did not abort.
        [ -f /tmp/n30 ] && echo RESULT after_fail=ok || echo RESULT after_fail=missing
        """
    )
    result = _run_in_image(podman_test_image, script)
    out = result.stdout
    assert "RESULT first=ok" in out, f"nested startup script did not run: {out!r} {result.stderr!r}"
    assert "RESULT after_fail=ok" in out, f"runner aborted on a failing script: {out!r}"
