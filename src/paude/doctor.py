"""Preflight checks for `paude doctor`."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PASS = "pass"  # noqa: S105
WARN = "warn"
FAIL = "fail"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str       # PASS | WARN | FAIL
    message: str
    hint: str = ""    # remediation hint (shown when not PASS)


def check_engine_installed(binary: str) -> CheckResult:
    """Is the container engine binary on PATH?"""
    if shutil.which(binary):
        return CheckResult(f"{binary} installed", PASS, f"{binary} found on PATH")
    return CheckResult(
        f"{binary} installed",
        FAIL,
        f"{binary} not found on PATH",
        hint=f"Install {binary} (https://podman.io or https://docker.com).",
    )


def check_engine_running(binary: str) -> CheckResult:
    """Does `<binary> info` succeed (engine usable)?"""
    if not shutil.which(binary):
        return CheckResult(
            f"{binary} usable",
            FAIL,
            f"{binary} not installed",
            hint=f"Install {binary} first.",
        )
    result = subprocess.run([binary, "info"], capture_output=True, text=True)
    if result.returncode == 0:
        return CheckResult(f"{binary} usable", PASS, f"{binary} info succeeded")
    return CheckResult(
        f"{binary} usable",
        FAIL,
        f"{binary} info failed",
        hint=f"Start/configure {binary} (rootless setup, machine, or daemon).",
    )


def check_oc_installed() -> CheckResult:
    """Is the OpenShift CLI (`oc`) on PATH?"""
    if shutil.which("oc"):
        return CheckResult("oc installed", PASS, "oc found on PATH")
    return CheckResult(
        "oc installed",
        FAIL,
        "oc not found on PATH",
        hint=(
            "Install the OpenShift CLI: "
            "https://docs.openshift.com/container-platform/latest/cli_reference/openshift_cli/getting-started-cli.html"
        ),
    )


def check_kubeconfig() -> CheckResult:
    """Is a kubeconfig available (KUBECONFIG env or ~/.kube/config)?"""
    kubeconfig_env = os.environ.get("KUBECONFIG", "")
    if kubeconfig_env and Path(kubeconfig_env).exists():
        return CheckResult("kubeconfig", PASS, f"KUBECONFIG={kubeconfig_env}")

    default_path = Path.home() / ".kube" / "config"
    if default_path.exists():
        return CheckResult("kubeconfig", PASS, f"Found {default_path}")

    return CheckResult(
        "kubeconfig",
        WARN,
        "No kubeconfig found",
        hint=(
            "Set the KUBECONFIG environment variable or create ~/.kube/config "
            "by logging in: `oc login <cluster-url>`"
        ),
    )


def run_checks(backend: str) -> list[CheckResult]:
    """Return the relevant preflight checks for the given backend.

    Args:
        backend: One of "podman", "docker", or "openshift".

    Returns:
        Ordered list of CheckResult objects.

    Raises:
        ValueError: If the backend name is not recognised.
    """
    if backend == "podman":
        return [
            check_engine_installed("podman"),
            check_engine_running("podman"),
        ]
    if backend == "docker":
        return [
            check_engine_installed("docker"),
            check_engine_running("docker"),
        ]
    if backend == "openshift":
        return [
            check_oc_installed(),
            check_kubeconfig(),
        ]
    raise ValueError(
        f"Unknown backend: {backend!r}. Choose podman, docker, or openshift."
    )
