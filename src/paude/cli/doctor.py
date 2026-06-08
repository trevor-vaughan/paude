"""Preflight check command (`paude doctor`)."""

from __future__ import annotations

import json
from typing import Annotated

import typer

from paude.cli.app import app
from paude.doctor import FAIL, PASS, WARN, run_checks


def _status_marker(status: str) -> str:
    """Return a plain-text status marker for human output."""
    if status == PASS:
        return "[PASS]"
    if status == WARN:
        return "[WARN]"
    return "[FAIL]"


@app.command("doctor")
def doctor_cmd(
    backend: Annotated[
        str,
        typer.Option(
            "--backend",
            help="Backend to check: podman, docker, or openshift.",
        ),
    ] = "podman",
    as_json: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Emit one JSON object per check instead of human-readable output.",
        ),
    ] = False,
) -> None:
    """Run host/backend preflight checks and report PASS/WARN/FAIL with fix hints."""
    results = run_checks(backend)
    any_fail = False

    for check in results:
        if check.status == FAIL:
            any_fail = True

        if as_json:
            typer.echo(
                json.dumps(
                    {
                        "name": check.name,
                        "status": check.status,
                        "message": check.message,
                        "hint": check.hint,
                    }
                )
            )
        else:
            marker = _status_marker(check.status)
            typer.echo(f"{marker} {check.name}: {check.message}")
            if check.hint and check.status != PASS:
                typer.echo(f"      hint: {check.hint}")

    if any_fail:
        raise typer.Exit(1)
