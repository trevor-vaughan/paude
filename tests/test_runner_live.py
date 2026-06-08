"""create_container userns/user flag tests."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock

from paude.container.runner import ContainerRunner


def _runner() -> ContainerRunner:
    engine = MagicMock()
    engine.binary = "podman"
    engine.run.return_value = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="cid\n", stderr=""
    )
    return ContainerRunner(engine=engine)


def test_create_container_emits_userns_and_user_when_set():
    runner = _runner()
    runner.create_container(
        name="c", image="img", mounts=[], env={}, workdir="/pvc",
        userns="keep-id:uid=1000,gid=1000", user="1000:1000",
    )
    args = list(runner.engine.run.call_args.args)
    assert "--userns" in args
    assert "keep-id:uid=1000,gid=1000" in args
    assert "--user" in args
    assert "1000:1000" in args


def test_create_container_omits_userns_user_by_default():
    runner = _runner()
    runner.create_container(
        name="c", image="img", mounts=[], env={}, workdir="/pvc",
    )
    args = list(runner.engine.run.call_args.args)
    assert "--userns" not in args
    assert "--user" not in args


def test_create_container_emits_run_flags_when_set():
    runner = _runner()
    runner.create_container(
        name="c", image="img", mounts=[], env={}, workdir="/pvc",
        run_flags=["--device", "/dev/fuse"],
    )
    args = list(runner.engine.run.call_args.args)
    assert "--device" in args
    assert "/dev/fuse" in args


def test_create_container_omits_run_flags_by_default():
    runner = _runner()
    runner.create_container(
        name="c", image="img", mounts=[], env={}, workdir="/pvc",
    )
    args = list(runner.engine.run.call_args.args)
    assert "--device" not in args
