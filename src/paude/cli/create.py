"""Session create command."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from paude.agents import get_agent
from paude.backends.podman.live import DEFAULT_LIVE_MASK
from paude.cli.app import BackendType, app
from paude.cli.helpers import (
    _expand_allowed_domains,
    _parse_agent_args,
    _prepare_session_create,
)
from paude.platform import is_linux


@app.command("create")
def session_create(
    name: Annotated[
        str | None,
        typer.Argument(help="Session name (auto-generated if not specified)"),
    ] = None,
    backend: Annotated[
        BackendType | None,
        typer.Option(
            "--backend",
            help="Container backend to use.",
        ),
    ] = None,
    yolo: Annotated[
        bool | None,
        typer.Option(
            "--yolo/--no-yolo",
            help="Enable YOLO mode (skip all permission prompts).",
        ),
    ] = None,
    allowed_domains: Annotated[
        list[str] | None,
        typer.Option(
            "--allowed-domains",
            help=(
                "Domains to allow network access. Can be repeated. "
                "Special values: 'all' (unrestricted), "
                "'default' (vertexai+python+github), "
                "'vertexai', 'python', 'golang', 'nodejs', "
                "'rust'. Default: 'default'."
            ),
        ),
    ] = None,
    rebuild: Annotated[
        bool,
        typer.Option(
            "--rebuild",
            help="Force rebuild of workspace container image.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Show configuration and what would be done, then exit.",
        ),
    ] = False,
    claude_args: Annotated[
        str | None,
        typer.Option(
            "--args",
            "-a",
            help="Arguments to pass to claude (e.g., -a '-p \"prompt\"').",
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Enable verbose output (affects --dry-run display).",
        ),
    ] = False,
    pvc_size: Annotated[
        str | None,
        typer.Option(
            "--pvc-size",
            help="PVC size for OpenShift (e.g., 10Gi).",
        ),
    ] = None,
    storage_class: Annotated[
        str | None,
        typer.Option(
            "--storage-class",
            help="Storage class for OpenShift.",
        ),
    ] = None,
    openshift_context: Annotated[
        str | None,
        typer.Option(
            "--openshift-context",
            help="Kubeconfig context for OpenShift.",
        ),
    ] = None,
    openshift_namespace: Annotated[
        str | None,
        typer.Option(
            "--openshift-namespace",
            help="OpenShift namespace (default: current context namespace).",
        ),
    ] = None,
    platform: Annotated[
        str | None,
        typer.Option(
            "--platform",
            help="Target platform for image builds (e.g., linux/amd64, linux/arm64).",
        ),
    ] = None,
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help=(
                "Agent to use: claude (default), codex, cursor, gascity, "
                "gemini, openclaw, opencode."
            ),
        ),
    ] = None,
    provider: Annotated[
        str | None,
        typer.Option(
            "--provider",
            help="Inference provider (e.g., vertex, openai, anthropic).",
        ),
    ] = None,
    git: Annotated[
        bool | None,
        typer.Option(
            "--git/--no-git",
            help="Set up git remote, push code+tags, configure origin.",
        ),
    ] = None,
    no_clone_origin: Annotated[
        bool,
        typer.Option(
            "--no-clone-origin",
            help="Skip cloning from origin in container (force full push).",
        ),
    ] = False,
    gpu: Annotated[
        str | None,
        typer.Option(
            "--gpu",
            help=(
                "Pass GPU devices to the container. "
                "Use --gpu without a value for all GPUs, "
                "or --gpu=device=0,1 for specific devices."
            ),
        ),
    ] = None,
    no_gpu: Annotated[
        bool,
        typer.Option(
            "--no-gpu",
            help="Explicitly disable GPU passthrough (overrides user defaults).",
        ),
    ] = False,
    otel_endpoint: Annotated[
        str | None,
        typer.Option(
            "--otel-endpoint",
            help="OTLP collector endpoint for telemetry export (e.g., http://collector:4318).",
        ),
    ] = None,
    host: Annotated[
        str | None,
        typer.Option(
            "--host",
            help="Remote host for container execution (user@hostname[:port]).",
        ),
    ] = None,
    ssh_key: Annotated[
        str | None,
        typer.Option(
            "--ssh-key",
            help="SSH private key path for remote host.",
        ),
    ] = None,
    live: Annotated[
        bool | None,
        typer.Option(
            "--live",
            help=(
                "Bind-mount the host working directory into the container "
                "(real-time edits, host-owned files). Opt-in; podman + Linux "
                "only. The network-filtering proxy stays active. See docs/SECURITY.md."
            ),
        ),
    ] = None,
    mount: Annotated[
        list[str] | None,
        typer.Option(
            "--mount",
            help=(
                "Bind a host directory into the session at "
                "/pvc/workspace/<basename> (repeatable; arbitrary paths). Use "
                "HOST:CONTAINER to set the in-container name. Implies --live; "
                "podman + Linux only."
            ),
        ),
    ] = None,
    live_mask: Annotated[
        list[str] | None,
        typer.Option(
            "--live-mask",
            help=(
                "In --live mode, force-mask exactly these directories with a "
                "per-session named volume, bypassing smart detection (repeatable). "
                "Without this flag, node_modules/.venv/target are masked only when "
                "present or implied by a project marker."
            ),
        ),
    ] = None,
    no_live_mask: Annotated[
        bool,
        typer.Option(
            "--no-live-mask",
            help=(
                "Disable all live masking (otherwise "
                f"{', '.join(DEFAULT_LIVE_MASK)} are shadowed by per-session volumes)."
            ),
        ),
    ] = False,
    read_only: Annotated[
        bool | None,
        typer.Option(
            "--read-only",
            help=(
                "In --live mode, mount the host workspace read-only (analyze "
                "without modifying the host)."
            ),
        ),
    ] = None,
    git_init_flag: Annotated[
        bool,
        typer.Option(
            "--git-init",
            help="Initialize a git repo in the workspace if needed (for --live "
                 "checkpoint protection).",
        ),
    ] = False,
    nested: Annotated[
        bool | None,
        typer.Option(
            "--nested",
            help=(
                "Enable rootless podman-in-podman inside the container. "
                "Opt-in; podman + Linux only. The network-filtering proxy stays "
                "active. Reduces isolation (SELinux off); see docs/SECURITY.md."
            ),
        ),
    ] = None,
    cache: Annotated[
        bool | None,
        typer.Option(
            "--cache/--no-cache",
            help=(
                "Mount shared persistent package-manager cache volumes "
                "(npm, pip, uv, cargo, go, ...) across sessions."
            ),
        ),
    ] = None,
    sync_config: Annotated[
        bool | None,
        typer.Option(
            "--sync-config/--no-sync-config",
            help=(
                "Mirror your host ~/.claude customizations (skills, agents, "
                "commands, output-styles, rules, CLAUDE.md, statusline) and "
                "~/.claude.json into the session. Copied, not bind-mounted, so "
                "the container cannot modify host config. Claude agents only."
            ),
        ),
    ] = None,
    cloud_creds: Annotated[
        bool | None,
        typer.Option(
            "--cloud-creds/--no-cloud-creds",
            help=(
                "Copy host cloud SDK credential files (AWS_SHARED_CREDENTIALS_FILE, "
                "AWS_CONFIG_FILE, KUBECONFIG) into the session. Only files that are "
                "set and exist are copied. Off by default. GCP credentials use the "
                "proxy model and are unaffected by this flag. "
                "See docs/SECURITY.md for the threat model."
            ),
        ),
    ] = None,
    claude_oauth: Annotated[
        bool | None,
        typer.Option(
            "--claude-oauth/--no-claude-oauth",
            help="Use Claude Code subscription (OAuth) for this session. The proxy "
            "injects the real token and piggybacks on Claude Code's native token "
            "refresh; the agent only sees a dummy credential. Subscription tokens "
            "may be used only to serve Claude Code (Anthropic ToS); requires "
            "PAUDE_CLAUDE_OAUTH_ACK=1. Claude agent + podman + Linux only. Off by "
            "default. See docs/SECURITY.md.",
        ),
    ] = None,
    plugins: Annotated[
        list[str] | None,
        typer.Option(
            "--plugin",
            help=(
                "Install a claude marketplace plugin by name (repeatable). "
                "Names are validated. With --sync-config, host "
                "~/.claude/plugins are also copied in and take precedence."
            ),
        ),
    ] = None,
    env_kv: Annotated[
        list[str] | None,
        typer.Option(
            "--env",
            help="Set a container env var (KEY=VALUE; repeatable).",
        ),
    ] = None,
    env_passthrough: Annotated[
        list[str] | None,
        typer.Option(
            "--env-passthrough",
            help=(
                "Forward a host env var by NAME into the container "
                "(repeatable; skipped if unset)."
            ),
        ),
    ] = None,
    extra_args: Annotated[
        str | None,
        typer.Option(
            "--extra-args",
            help=(
                "Raw flags appended to the container run command (advanced; "
                "bypasses paude's curated flags). Requires PAUDE_EXTRA_ARGS_ACK=1."
            ),
        ),
    ] = None,
) -> None:
    """Create a new persistent session (does not start it)."""
    from paude.config import detect_config, parse_config
    from paude.config.resolver import resolve_create_options
    from paude.config.user_config import load_user_defaults

    workspace = Path.cwd()

    # Load user defaults
    user_defaults = load_user_defaults()

    # Detect and parse project config
    config_file = detect_config(workspace)
    config = None
    if config_file:
        try:
            config = parse_config(config_file)
        except Exception as e:
            typer.echo(f"Error parsing config: {e}", err=True)
            raise typer.Exit(1) from None

    # Resolve --gpu / --no-gpu: --no-gpu disables (even if user default is set)
    cli_gpu: str | None = gpu
    if no_gpu:
        cli_gpu = ""  # empty string sentinel = explicitly disabled

    # Resolve layered configuration
    resolved = resolve_create_options(
        cli_backend=backend.value if backend is not None else None,
        cli_agent=agent,
        cli_provider=provider,
        cli_yolo=yolo,
        cli_git=git,
        cli_pvc_size=pvc_size,
        cli_platform=platform,
        cli_openshift_context=openshift_context,
        cli_openshift_namespace=openshift_namespace,
        cli_gpu=cli_gpu,
        cli_allowed_domains=allowed_domains,
        cli_otel_endpoint=otel_endpoint,
        cli_cache=cache,
        cli_sync_config=sync_config,
        cli_nested=nested,
        cli_live=live,
        cli_read_only=read_only,
        cli_cloud_creds=cloud_creds,
        cli_claude_oauth=claude_oauth,
        project_config=config,
        user_defaults=user_defaults,
    )

    # Extract resolved values
    r_backend = BackendType(resolved.backend.value)
    r_agent = resolved.agent.value
    r_provider = resolved.provider.value
    r_yolo = resolved.yolo.value
    r_git = resolved.git.value
    r_pvc_size = resolved.pvc_size.value
    r_platform = resolved.platform.value
    r_openshift_context = resolved.openshift_context.value
    r_openshift_namespace = resolved.openshift_namespace.value
    # Empty string means explicitly disabled via --no-gpu
    r_gpu = resolved.gpu.value or None
    r_openshift_resources = resolved.openshift_resources.value
    r_openshift_build_resources = resolved.openshift_build_resources.value
    r_otel_endpoint = resolved.otel_endpoint.value
    r_cache = resolved.cache.value
    r_sync_config = resolved.sync_config.value
    r_nested = resolved.nested.value
    r_live = resolved.live.value
    r_read_only = resolved.read_only.value
    r_cloud_creds = resolved.cloud_creds.value
    r_claude_oauth = resolved.claude_oauth.value

    # Use resolved domains, or fall back to ["default"] if nothing configured
    r_allowed_domains: list[str] | None = (
        resolved.allowed_domains if resolved.allowed_domains else None
    )

    if r_claude_oauth:
        if r_agent != "claude":
            typer.echo(
                "Error: --claude-oauth is only supported with the claude agent.",
                err=True,
            )
            raise typer.Exit(1)
        # Openshift check is intentionally before the generic non-podman catch-all:
        # it gives a clearer, backend-specific message even though openshift is
        # also non-podman.
        if r_backend == BackendType.openshift:
            typer.echo(
                "Error: --claude-oauth is not supported with --backend openshift.",
                err=True,
            )
            raise typer.Exit(1)
        if r_backend != BackendType.podman:
            typer.echo(
                "Error: --claude-oauth requires the podman backend.",
                err=True,
            )
            raise typer.Exit(1)
        if not is_linux():
            typer.echo(
                "Error: --claude-oauth requires Linux (podman bind-mounts are "
                "Linux-only).",
                err=True,
            )
            raise typer.Exit(1)
        if host is not None:
            typer.echo(
                "Error: --claude-oauth is not supported with --host (remote sessions); "
                "it requires a local podman + Linux host.",
                err=True,
            )
            raise typer.Exit(1)
        # --claude-oauth uses the subscription provider exclusively.
        if provider is not None:
            typer.echo(
                "Error: --claude-oauth uses the 'subscription' provider; "
                "do not combine with --provider.",
                err=True,
            )
            raise typer.Exit(1)
        r_provider = "subscription"
        # Keep resolved in sync so dry-run output reflects the override.
        resolved.provider = resolved.provider.__class__("subscription", "cli")
        from paude.claude_oauth import ClaudeOAuthError, resolve_oauth_assets

        try:
            # Validate host credentials exist now; the sync step writes the
            # dummy into the agent container at start time.
            resolve_oauth_assets()
        except ClaudeOAuthError as e:
            typer.echo(f"Error: {e}", err=True)
            raise typer.Exit(1) from None
        # Terms-of-service acknowledgement gate. A Claude subscription token may
        # be used only to serve Claude Code; using it for any other purpose
        # violates Anthropic's terms. Require an explicit opt-in so the feature
        # cannot be enabled silently (e.g. via defaults.json) without the user
        # accepting that constraint. Mirrors the PAUDE_EXTRA_ARGS_ACK gate.
        if os.environ.get("PAUDE_CLAUDE_OAUTH_ACK") != "1":
            typer.echo(
                "Error: --claude-oauth injects your Claude subscription token, "
                "which Anthropic's terms of service permit only for serving "
                "Claude Code. Set PAUDE_CLAUDE_OAUTH_ACK=1 to acknowledge this "
                "and enable the feature. See docs/SECURITY.md.",
                err=True,
            )
            raise typer.Exit(1)

    # Validate agent name and provider combination
    try:
        get_agent(r_agent, provider=r_provider)
    except ValueError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1) from None

    # Handle dry-run mode
    if dry_run:
        from paude.cli.helpers import _get_provider_aliases
        from paude.dry_run import show_dry_run

        parsed_args = _parse_agent_args(claude_args)
        agent_instance = get_agent(r_agent, provider=r_provider)

        expanded = _expand_allowed_domains(
            r_allowed_domains,
            extra_aliases=agent_instance.config.extra_domain_aliases,
            provider_aliases=_get_provider_aliases(r_provider, r_agent),
        )
        show_dry_run(
            flags={
                "allowed_domains": expanded,
                "rebuild": rebuild,
                "verbose": verbose,
                "claude_args": parsed_args,
            },
            resolved=resolved,
        )
        raise typer.Exit()

    # Validate --host
    if host and r_backend == BackendType.openshift:
        typer.echo(
            "Error: --host is not supported with --backend openshift.",
            err=True,
        )
        raise typer.Exit(1)

    mount_specs = mount or []
    if mount_specs:
        if r_backend == BackendType.openshift:
            typer.echo(
                "Error: --mount is not supported with --backend openshift.",
                err=True,
            )
            raise typer.Exit(1)
        # --mount turns on the live-bind machinery (host-owned files, proxy active).
        r_live = True
        # Pre-validate specs so duplicate/invalid names fail before any backend work.
        from paude.backends.podman.live import parse_mount_spec

        seen_names: set[str] = set()
        for spec in mount_specs:
            try:
                _, container_name = parse_mount_spec(spec)
            except ValueError as e:
                typer.echo(f"Error: {e}", err=True)
                raise typer.Exit(1) from None
            if container_name in seen_names:
                typer.echo(
                    f"Error: duplicate mount target '/pvc/workspace/{container_name}'. "
                    "Use --mount HOST:CONTAINER to give each directory a distinct "
                    "in-container name.",
                    err=True,
                )
                raise typer.Exit(1)
            seen_names.add(container_name)

    if r_live and r_backend == BackendType.openshift:
        typer.echo(
            "Error: --live is not supported with --backend openshift.",
            err=True,
        )
        raise typer.Exit(1)

    if r_nested and r_backend == BackendType.openshift:
        typer.echo(
            "Error: --nested is not supported with --backend openshift.",
            err=True,
        )
        raise typer.Exit(1)

    if extra_args is not None:
        if r_backend == BackendType.openshift:
            typer.echo(
                "Error: --extra-args is not supported with --backend openshift.",
                err=True,
            )
            raise typer.Exit(1)
        if os.environ.get("PAUDE_EXTRA_ARGS_ACK") != "1":
            typer.echo(
                "Error: --extra-args bypasses paude's curated container flags and "
                "may reduce isolation. Set PAUDE_EXTRA_ARGS_ACK=1 to acknowledge "
                "and proceed.",
                err=True,
            )
            raise typer.Exit(1)

    if ssh_key and not host:
        typer.echo(
            "Error: --ssh-key requires --host.",
            err=True,
        )
        raise typer.Exit(1)

    # Build SSH transport if --host is specified
    ssh_transport = None
    parsed_ssh_host: str | None = None
    ssh_port: int | None = None
    if host:
        from paude.transport.ssh import SshTransport, parse_ssh_host

        parsed_ssh_host, ssh_port = parse_ssh_host(host)
        ssh_transport = SshTransport(parsed_ssh_host, key=ssh_key, port=ssh_port)
        try:
            typer.echo(
                f"Validating SSH connection to {parsed_ssh_host}...",
                err=True,
            )
            ssh_transport.validate()
            ssh_transport.validate_engine(r_backend.value)
        except RuntimeError as e:
            typer.echo(f"Error: {e}", err=True)
            raise typer.Exit(1) from None

    # Shared pre-create: parse args, build env, expand domains, show warnings
    expanded_domains, parsed_args, env, unrestricted = _prepare_session_create(
        allowed_domains=r_allowed_domains,
        yolo=r_yolo,
        claude_args=claude_args,
        config_obj=config,
        agent_name=r_agent,
        provider_name=r_provider,
        otel_endpoint=r_otel_endpoint,
    )

    # Merge user-supplied --env / --env-passthrough overrides into the session env
    from paude.environment import parse_env_overrides

    try:
        overrides = parse_env_overrides(env_kv or [], env_passthrough or [])
    except ValueError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1) from None
    env.update(overrides)

    # Compute OTEL proxy ports (non-standard ports to allow through proxy)
    otel_ports: list[int] = []
    if r_otel_endpoint:
        from paude.otel import otel_proxy_ports

        otel_ports = otel_proxy_ports(r_otel_endpoint)

    if not r_live or no_live_mask:
        if no_live_mask and live_mask:
            typer.echo(
                "Note: --no-live-mask disables masking;"
                " --live-mask entries are ignored.",
                err=True,
            )
        effective_live_mask: list[str] = []
        live_mask_force = False
    elif live_mask:
        effective_live_mask = list(live_mask)
        live_mask_force = True
    else:
        effective_live_mask = list(DEFAULT_LIVE_MASK)
        live_mask_force = False

    for _m in effective_live_mask:
        if not _m or "/" in _m or _m in (".", ".."):
            typer.echo(
                f"Error: invalid --live-mask entry '{_m}'. "
                "Each value must be a directory name directly under the workspace "
                "(no '/', not '.' or '..').",
                err=True,
            )
            raise typer.Exit(1)

    if r_live and r_git:
        typer.echo(
            "Note: --git is ignored in --live mode; the workspace syncs via the "
            "bind-mount, not a git remote.",
            err=True,
        )
        r_git = False

    if r_live:
        from datetime import UTC, datetime

        from paude import git_checkpoint

        ts = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        if mount_specs:
            # Checkpoint each mounted host dir that is a git repo (tagged by name).
            from paude.backends.podman.live import parse_mount_spec

            for spec in mount_specs:
                host, container_name = parse_mount_spec(spec)
                host_path = Path(host)
                if git_checkpoint.is_git_repo(host_path):
                    tag = git_checkpoint.create_checkpoint_tag(
                        host_path, container_name, ts
                    )
                    if tag:
                        typer.echo(
                            f"Created live checkpoint tag in {host}: {tag}", err=True
                        )
        else:
            if not git_checkpoint.is_git_repo(workspace):
                if git_init_flag:
                    git_checkpoint.git_init(workspace)
                    typer.echo(f"Initialized git repository in {workspace}.", err=True)
                else:
                    typer.echo(
                        "Note: workspace is not a git repository; skipping live "
                        "checkpoint. Use --git-init to enable checkpoint protection.",
                        err=True,
                    )
            if git_checkpoint.is_git_repo(workspace):
                tag = git_checkpoint.create_checkpoint_tag(workspace, name, ts)
                if tag:
                    typer.echo(f"Created live checkpoint tag: {tag}", err=True)

    if r_backend in (BackendType.podman, BackendType.docker):
        from paude.cli.create_podman import create_podman_session

        # Apply cloud credential env-var rewrites so the container env points at
        # the fixed in-container paths under /credentials/. Files are copied in
        # at start time by the ConfigSyncer (cloud_creds=True).
        if r_cloud_creds:
            from paude.credfiles import credfile_env_overrides, resolve_credfiles

            env.update(credfile_env_overrides(resolve_credfiles()))

        create_podman_session(
            name=name,
            workspace=workspace,
            config=config,
            env=env,
            expanded_domains=expanded_domains,
            unrestricted=unrestricted,
            parsed_args=parsed_args,
            yolo=r_yolo,
            git=r_git,
            no_clone_origin=no_clone_origin,
            rebuild=rebuild,
            platform=r_platform,
            agent_name=r_agent,
            provider_name=r_provider,
            engine_binary=r_backend.value,
            ssh_host=parsed_ssh_host,
            ssh_key=ssh_key,
            transport=ssh_transport,
            gpu=r_gpu,
            otel_ports=otel_ports,
            otel_endpoint=r_otel_endpoint,
            live=r_live,
            live_mask=effective_live_mask,
            live_mask_force=live_mask_force,
            mount_dirs=mount_specs,
            nested=r_nested,
            read_only=r_read_only,
            cache=r_cache,
            sync_config=r_sync_config,
            cloud_creds=r_cloud_creds,
            claude_oauth=r_claude_oauth,
            plugins=plugins or [],
            extra_args=extra_args,
        )
    else:
        from paude.cli.create_openshift import create_openshift_session

        create_openshift_session(
            name=name,
            workspace=workspace,
            config=config,
            env=env,
            expanded_domains=expanded_domains,
            unrestricted=unrestricted,
            parsed_args=parsed_args,
            yolo=r_yolo,
            git=r_git,
            no_clone_origin=no_clone_origin,
            rebuild=rebuild,
            pvc_size=r_pvc_size,
            storage_class=storage_class,
            openshift_context=r_openshift_context,
            openshift_namespace=r_openshift_namespace,
            agent_name=r_agent,
            provider_name=r_provider,
            gpu=r_gpu,
            resources=r_openshift_resources,
            build_resources=r_openshift_build_resources,
            otel_ports=otel_ports,
            otel_endpoint=r_otel_endpoint,
        )
