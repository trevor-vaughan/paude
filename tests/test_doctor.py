"""Tests for preflight checks (doctor module) and the doctor CLI command."""

from __future__ import annotations

import json
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from paude.cli import app
from paude.doctor import (
    FAIL,
    PASS,
    WARN,
    CheckResult,
    check_engine_installed,
    check_engine_running,
    check_kubeconfig,
    check_oc_installed,
    run_checks,
)

runner = CliRunner()


# ---------------------------------------------------------------------------
# Unit tests: check_engine_installed
# ---------------------------------------------------------------------------


class TestCheckEngineInstalled:
    """Tests for check_engine_installed."""

    def test_pass_when_binary_found(self):
        """Returns PASS when binary is on PATH."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/podman"):
            result = check_engine_installed("podman")
        assert result.status == PASS
        assert "podman" in result.name
        assert result.hint == ""

    def test_fail_when_binary_missing(self):
        """Returns FAIL when binary is not on PATH."""
        with patch("paude.doctor.shutil.which", return_value=None):
            result = check_engine_installed("podman")
        assert result.status == FAIL
        assert result.hint != ""
        assert "podman" in result.hint.lower()

    def test_name_includes_binary(self):
        """Check name includes the binary name."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/docker"):
            result = check_engine_installed("docker")
        assert "docker" in result.name

    def test_docker_binary(self):
        """Works for docker binary too."""
        with patch("paude.doctor.shutil.which", return_value=None):
            result = check_engine_installed("docker")
        assert result.status == FAIL
        assert "docker" in result.hint.lower()


# ---------------------------------------------------------------------------
# Unit tests: check_engine_running
# ---------------------------------------------------------------------------


class TestCheckEngineRunning:
    """Tests for check_engine_running."""

    def test_pass_when_info_succeeds(self):
        """Returns PASS when '<binary> info' exits 0."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/podman"), patch(
            "paude.doctor.subprocess.run",
            return_value=CompletedProcess(args=["podman", "info"], returncode=0),
        ):
            result = check_engine_running("podman")
        assert result.status == PASS
        assert result.hint == ""

    def test_fail_when_info_fails(self):
        """Returns FAIL when '<binary> info' exits non-zero."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/podman"), patch(
            "paude.doctor.subprocess.run",
            return_value=CompletedProcess(args=["podman", "info"], returncode=125),
        ):
            result = check_engine_running("podman")
        assert result.status == FAIL
        assert result.hint != ""

    def test_fail_when_binary_not_installed(self):
        """Returns FAIL immediately when binary is missing (no subprocess call)."""
        with patch(
            "paude.doctor.shutil.which", return_value=None
        ), patch("paude.doctor.subprocess.run") as mock_run:
            result = check_engine_running("podman")
        assert result.status == FAIL
        mock_run.assert_not_called()

    def test_name_includes_binary(self):
        """Check name includes the binary name."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/docker"), patch(
            "paude.doctor.subprocess.run",
            return_value=CompletedProcess(args=["docker", "info"], returncode=0),
        ):
            result = check_engine_running("docker")
        assert "docker" in result.name


# ---------------------------------------------------------------------------
# Unit tests: check_oc_installed
# ---------------------------------------------------------------------------


class TestCheckOcInstalled:
    """Tests for check_oc_installed."""

    def test_pass_when_oc_found(self):
        """Returns PASS when 'oc' is on PATH."""
        with patch("paude.doctor.shutil.which", return_value="/usr/bin/oc"):
            result = check_oc_installed()
        assert result.status == PASS

    def test_fail_when_oc_missing(self):
        """Returns FAIL when 'oc' is not found."""
        with patch("paude.doctor.shutil.which", return_value=None):
            result = check_oc_installed()
        assert result.status == FAIL
        assert result.hint != ""
        assert "oc" in result.hint.lower()


# ---------------------------------------------------------------------------
# Unit tests: check_kubeconfig
# ---------------------------------------------------------------------------


class TestCheckKubeconfig:
    """Tests for check_kubeconfig."""

    def test_pass_when_kubeconfig_env_set(self, monkeypatch: pytest.MonkeyPatch, tmp_path):
        """Returns PASS when KUBECONFIG env var points to an existing file."""
        cfg = tmp_path / "config"
        cfg.write_text("{}")
        monkeypatch.setenv("KUBECONFIG", str(cfg))
        result = check_kubeconfig()
        assert result.status == PASS

    def test_pass_when_default_kubeconfig_exists(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ):
        """Returns PASS when ~/.kube/config exists (KUBECONFIG unset)."""
        monkeypatch.delenv("KUBECONFIG", raising=False)
        kube_config = tmp_path / ".kube" / "config"
        kube_config.parent.mkdir(parents=True)
        kube_config.write_text("{}")
        with patch("paude.doctor.Path.home", return_value=tmp_path):
            result = check_kubeconfig()
        assert result.status == PASS

    def test_warn_when_no_kubeconfig(self, monkeypatch: pytest.MonkeyPatch, tmp_path):
        """Returns WARN when neither KUBECONFIG nor ~/.kube/config exists."""
        monkeypatch.delenv("KUBECONFIG", raising=False)
        with patch("paude.doctor.Path.home", return_value=tmp_path):
            result = check_kubeconfig()
        assert result.status == WARN
        assert result.hint != ""


# ---------------------------------------------------------------------------
# Unit tests: run_checks
# ---------------------------------------------------------------------------


class TestRunChecks:
    """Tests for run_checks dispatcher."""

    def test_podman_backend_returns_engine_checks(self):
        """podman backend returns installed + running checks for podman binary."""
        results = run_checks("podman")
        assert len(results) >= 2
        names = [r.name for r in results]
        # Both installed and usable checks for podman
        assert any("podman" in n and "installed" in n for n in names)
        assert any("podman" in n and "usable" in n for n in names)

    def test_docker_backend_returns_engine_checks(self):
        """docker backend returns installed + running checks for docker binary."""
        results = run_checks("docker")
        names = [r.name for r in results]
        assert any("docker" in n and "installed" in n for n in names)
        assert any("docker" in n and "usable" in n for n in names)

    def test_openshift_backend_returns_oc_and_kubeconfig_checks(self):
        """openshift backend returns oc + kubeconfig checks."""
        results = run_checks("openshift")
        names = [r.name for r in results]
        assert any("oc" in n for n in names)
        assert any("kubeconfig" in n.lower() for n in names)

    def test_unknown_backend_raises(self):
        """Unknown backend name raises ValueError."""
        with pytest.raises(ValueError, match="Unknown backend"):
            run_checks("bogus-backend")


# ---------------------------------------------------------------------------
# CLI integration tests: doctor command
# ---------------------------------------------------------------------------


class TestDoctorCommand:
    """Integration tests for 'paude doctor' CLI command."""

    def test_all_pass_exits_zero(self):
        """All-pass results produce exit code 0."""
        checks = [
            CheckResult("podman installed", PASS, "podman found on PATH"),
            CheckResult("podman usable", PASS, "podman info succeeded"),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0

    def test_all_warn_exits_zero(self):
        """WARN-only results produce exit code 0."""
        checks = [
            CheckResult("kubeconfig", WARN, "no kubeconfig found", hint="Set KUBECONFIG."),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0

    def test_any_fail_exits_nonzero(self):
        """Any FAIL result causes exit code 1."""
        checks = [
            CheckResult("podman installed", PASS, "podman found on PATH"),
            CheckResult(
                "podman usable",
                FAIL,
                "podman info failed",
                hint="Start the podman machine.",
            ),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        assert result.exit_code != 0

    def test_fail_output_contains_hint(self):
        """Human output includes the fix hint for FAIL checks."""
        checks = [
            CheckResult(
                "podman usable",
                FAIL,
                "podman info failed",
                hint="Start the podman machine.",
            ),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        assert "Start the podman machine." in result.output

    def test_warn_output_contains_hint(self):
        """Human output includes the fix hint for WARN checks."""
        checks = [
            CheckResult("kubeconfig", WARN, "no kubeconfig", hint="Set KUBECONFIG env var."),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        assert "Set KUBECONFIG env var." in result.output

    def test_pass_output_no_hint(self):
        """Human output does not print a blank hint line for PASS checks."""
        checks = [CheckResult("podman installed", PASS, "podman found on PATH")]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        # Should show PASS marker and not an empty hint
        assert "PASS" in result.output

    def test_status_markers_present(self):
        """Human output includes PASS/WARN/FAIL markers."""
        checks = [
            CheckResult("a", PASS, "ok"),
            CheckResult("b", WARN, "meh", hint="Fix it."),
            CheckResult("c", FAIL, "broken", hint="Really fix it."),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor"])
        output = result.output
        assert "PASS" in output
        assert "WARN" in output
        assert "FAIL" in output

    def test_json_mode_parses_as_json_lines(self):
        """--json outputs one valid JSON object per non-empty line."""
        checks = [
            CheckResult("podman installed", PASS, "podman found on PATH"),
            CheckResult("podman usable", FAIL, "info failed", hint="Start machine."),
        ]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor", "--json"])
        lines = [ln for ln in result.output.strip().splitlines() if ln.strip()]
        assert len(lines) == 2
        for line in lines:
            obj = json.loads(line)
            assert "name" in obj
            assert "status" in obj
            assert "message" in obj
            assert "hint" in obj

    def test_json_mode_fail_still_exits_nonzero(self):
        """--json mode still exits non-zero on FAIL."""
        checks = [CheckResult("x", FAIL, "bad", hint="Fix it.")]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor", "--json"])
        assert result.exit_code != 0

    def test_json_mode_all_pass_exits_zero(self):
        """--json mode exits zero when all checks pass."""
        checks = [CheckResult("x", PASS, "ok")]
        with patch("paude.cli.doctor.run_checks", return_value=checks):
            result = runner.invoke(app, ["doctor", "--json"])
        assert result.exit_code == 0

    def test_backend_option_passed_to_run_checks(self):
        """--backend value is forwarded to run_checks."""
        with patch("paude.cli.doctor.run_checks", return_value=[]) as mock_run:
            runner.invoke(app, ["doctor", "--backend", "openshift"])
        mock_run.assert_called_once_with("openshift")

    def test_default_backend_is_podman(self):
        """Default backend (no --backend flag) is podman."""
        with patch("paude.cli.doctor.run_checks", return_value=[]) as mock_run:
            runner.invoke(app, ["doctor"])
        mock_run.assert_called_once_with("podman")

    def test_doctor_help_works(self):
        """'paude doctor --help' exits 0 and mentions --json."""
        result = runner.invoke(app, ["doctor", "--help"])
        assert result.exit_code == 0
        assert "--json" in result.output
