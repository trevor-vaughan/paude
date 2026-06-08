"""Update command: refresh the agent/LLM tooling layer.

`paude update` rebuilds only the runtime agent layer (re-installing the latest
agent CLI / LLM tools) by busting the cache on the agent-install layer. The
heavy base image is reused, never rebuilt.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import typer

from paude.cli.app import app


@app.command("update")
def runtime_update(
    agent: Annotated[
        str,
        typer.Option("--agent", help="Agent whose runtime layer to refresh."),
    ] = "claude",
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="Inference provider (e.g., vertex, openai)."),
    ] = None,
    engine: Annotated[
        str,
        typer.Option(
            "--engine",
            help="Container engine binary to build with (podman or docker).",
        ),
    ] = "podman",
    platform: Annotated[
        str | None,
        typer.Option(
            "--platform",
            help="Build platform (e.g., linux/amd64). Defaults to native.",
        ),
    ] = None,
) -> None:
    """Refresh the agent/LLM tools without rebuilding the base image.

    Rebuilds only the runtime agent layer, re-installing the latest agent CLI
    and LLM tooling. The base image is reused, so this is far faster than a
    full rebuild. New sessions created afterward pick up the refreshed layer.
    """
    from paude.agents import get_agent
    from paude.cli.helpers import _detect_dev_script_dir
    from paude.container import ImageManager
    from paude.container.engine import ContainerEngine

    engine_instance = ContainerEngine(engine)
    agent_instance = get_agent(agent, provider=provider)
    image_manager = ImageManager(
        script_dir=_detect_dev_script_dir(),
        platform=platform,
        agent=agent_instance,
        engine=engine_instance,
    )

    cache_bust = datetime.now(UTC).strftime("%Y%m%d%H%M%S")

    agent_display = agent_instance.config.display_name
    typer.echo(f"Refreshing {agent_display} runtime layer...", err=True)

    try:
        tag = image_manager.update_runtime_image(cache_bust=cache_bust)
    except Exception as e:
        typer.echo(f"Error updating runtime image: {e}", err=True)
        raise typer.Exit(1) from None

    typer.echo(f"Updated runtime image: {tag}")
    typer.echo(
        f"{agent_display} tooling refreshed. New sessions will use the "
        "updated layer."
    )
