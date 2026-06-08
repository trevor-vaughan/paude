"""Configuration synchronization for Podman containers.

Uses podman cp/exec to copy host config files into /credentials/
so the entrypoint's setup_credentials() processes them.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

from paude.backends.sync_base import CONFIG_PATH, BaseConfigSyncer
from paude.container.engine import ContainerEngine


def _build_deref_tar(local_dir: str) -> bytes:
    """Build an in-memory tar of ``local_dir`` with symlinks dereferenced.

    The archive is rooted at the directory's basename (e.g. ``skills/...``) so
    extraction into a destination directory recreates ``<dest>/skills/``.
    Valid symlinks are followed and stored as their target's content; dangling
    symlinks are skipped rather than aborting the copy. Mirrors the
    ``find -L … ! -type l | tar -h`` pattern used by the host sync reference.
    """
    root = Path(local_dir)
    base = root.name
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", dereference=True) as tar:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
            # Sort for deterministic archive ordering.
            dirnames.sort()
            rel_dir = os.path.relpath(dirpath, root)
            arc_dir = base if rel_dir == "." else os.path.join(base, rel_dir)
            tar.add(dirpath, arcname=arc_dir, recursive=False)
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                # Skip dangling symlinks: their target does not exist.
                if not os.path.exists(full):
                    continue
                arcname = os.path.join(arc_dir, name)
                # dereference: store the (resolved) regular file content.
                tar.add(full, arcname=arcname, recursive=False)
    return buf.getvalue()


class ConfigSyncer(BaseConfigSyncer):
    """Podman-specific config syncer using podman cp/exec."""

    def __init__(
        self,
        engine: ContainerEngine,
        *,
        sync_config: bool = False,
        cloud_creds: bool = False,
        claude_oauth: bool = False,
    ) -> None:
        self._engine = engine
        self._target = ""
        self.sync_config = sync_config
        self.cloud_creds = cloud_creds
        self.claude_oauth = claude_oauth

    def sync(self, cname: str, agent_name: str) -> None:
        """Run a full config sync to /credentials/ in the container.

        Skipped for SSH remotes which use bind mounts instead.
        """
        if self._engine.is_remote:
            return

        self._target = cname

        self._prepare_directory()
        self._sync_config_files(agent_name)
        self._finalize()

    # -- transport implementation ------------------------------------------

    def _run_step(self, *args: str, context: str) -> bool:
        result = self._engine.run(*args, check=False)
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            detail = f": {stderr}" if stderr else ""
            print(
                f"Warning: podman config sync step failed ({context}){detail}",
                file=sys.stderr,
            )
            return False
        return True

    def _copy_file(self, local_path: str, container_path: str, *, context: str) -> bool:
        return self._run_step(
            "cp",
            local_path,
            f"{self._target}:{container_path}",
            context=context,
        )

    def _ensure_dir(self, container_path: str, *, context: str) -> bool:
        return self._run_step(
            "exec",
            self._target,
            "mkdir",
            "-p",
            container_path,
            context=context,
        )

    def _copy_dir(self, local_dir: str, container_path: str, *, context: str) -> bool:
        """Copy a host directory tree into ``container_path`` in the container.

        Builds a tar archive in memory with symlinks dereferenced and dangling
        symlinks skipped (see _build_deref_tar), then extracts it into the
        destination via ``<engine> exec -i <target> tar -C <dest> -xf -``. The
        destination directory is created first so extraction lands inside it.
        """
        if not self._ensure_dir(container_path, context=f"create dir for {context}"):
            return False

        archive = _build_deref_tar(local_dir)
        cmd = [
            self._engine.binary,
            "exec",
            "-i",
            self._target,
            "tar",
            "-C",
            container_path,
            "-xf",
            "-",
        ]
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                cmd,
                input=archive,
                capture_output=True,
                check=False,
            )
        except OSError as exc:
            print(
                f"Warning: podman config sync step failed ({context}): {exc}",
                file=sys.stderr,
            )
            return False
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            detail = f": {stderr}" if stderr else ""
            print(
                f"Warning: podman config sync step failed ({context}){detail}",
                file=sys.stderr,
            )
            return False
        return True

    def _prepare_directory(self) -> None:
        t = self._target
        self._run_step(
            "exec",
            "--user",
            "root",
            t,
            "mkdir",
            "-p",
            CONFIG_PATH,
            context="create credentials directory",
        )
        self._run_step(
            "exec",
            "--user",
            "root",
            t,
            "chown",
            "paude:0",
            CONFIG_PATH,
            context="set credentials directory ownership",
        )

    def _finalize(self) -> None:
        t = self._target
        self._run_step(
            "exec",
            "--user",
            "root",
            t,
            "chown",
            "-R",
            "paude:0",
            CONFIG_PATH,
            context="set credentials ownership recursively",
        )
        self._run_step(
            "exec",
            "--user",
            "root",
            t,
            "touch",
            f"{CONFIG_PATH}/.ready",
            context="create credentials ready marker",
        )
