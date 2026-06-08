"""opencode CLI agent implementation."""

from __future__ import annotations

from pathlib import Path

from paude.agents.base import (
    AgentConfig,
    build_environment_from_config,
    build_provider_credentials,
    pipefail_install_lines,
)

# Provider API keys opencode reads. opencode is provider-agnostic: it uses
# whichever provider its config selects, so every supported key is delivered
# as a secret regardless of the resolved --provider. Mirrors the upstream
# list from agents/opencode/manifest.sh in the riotbox reference.
_PROVIDER_SECRET_ENV_VARS = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
    "DEEPSEEK_API_KEY",
    "XAI_API_KEY",
]

# Official opencode installer. The installer hardcodes the install target at
# $HOME/.opencode/bin and edits .bashrc to extend PATH; --no-modify-path skips
# the .bashrc edit (paude manages PATH explicitly), then we move the binary
# into the standard user-local bin dir so no extra PATH entry is needed. The
# target dir does not exist in the base image, so it must be created before the
# move (mkdir -p), otherwise mv fails with "No such file or directory".
_INSTALL_SCRIPT = (
    'mkdir -p "$HOME/.local/bin" && '
    "curl -fsSL https://opencode.ai/install | bash -s -- --no-modify-path && "
    'mv "$HOME/.opencode/bin/opencode" "$HOME/.local/bin/opencode"'
)


class OpenCodeAgent:
    """opencode CLI agent implementation."""

    def __init__(self, provider: str | None = None) -> None:
        creds = build_provider_credentials("opencode", provider)
        # opencode reads every provider key from its config, so deliver them
        # all as secrets. Merge the resolved provider's secret vars (if any)
        # with the full provider key list, de-duplicating while preserving
        # order.
        secret_env_vars: list[str] = []
        for var in [*creds.secret_env_vars, *_PROVIDER_SECRET_ENV_VARS]:
            if var not in secret_env_vars:
                secret_env_vars.append(var)
        self._config = AgentConfig(
            name="opencode",
            display_name="opencode",
            process_name="opencode",
            session_name="opencode",
            install_script=_INSTALL_SCRIPT,
            install_dir=".local/bin",
            env_vars={
                "OPENCODE_DISABLE_AUTOUPDATE": "1",
                "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
            },
            passthrough_env_vars=creds.passthrough_env_vars,
            secret_env_vars=secret_env_vars,
            passthrough_env_prefixes=creds.passthrough_env_prefixes,
            config_dir_name=".config/opencode",
            config_file_name=None,
            activity_files=[],
            yolo_flag="--dangerously-skip-permissions",
            clear_command=None,
            extra_domain_aliases=["opencode"],
            provider=creds.resolved_provider_name,
        )

    @property
    def config(self) -> AgentConfig:
        return self._config

    def dockerfile_install_lines(self, container_home: str) -> list[str]:
        return [
            "",
            "# Install opencode CLI",
            "USER paude",
            f"WORKDIR {container_home}",
            *pipefail_install_lines(self._config, container_home),
            "",
            f'ENV PATH="{container_home}/{self._config.install_dir}:$PATH"',
        ]

    def apply_sandbox_config(
        self, home: str, workspace: str, args: str, *, yolo: bool = False
    ) -> str:
        """Write opencode config with the riotbox-mandatory overrides forced.

        Merges any pre-existing opencode.jsonc with the mandatory keys for the
        disposable-container threat model: permission=allow (the container is
        the sandbox), share=disabled (no session telemetry), autoupdate=false
        (the image pins opencode at build time). Idempotent.
        """
        config_dir = f"{home}/.config/opencode"
        config_file = f"{config_dir}/opencode.jsonc"
        return f"""\
#!/bin/bash
mkdir -p "{config_dir}" 2>/dev/null || true
existing='{{}}'
if [ -f "{config_file}" ]; then
    parsed=$(jq -c '.' "{config_file}" 2>/dev/null) && existing="$parsed"
fi
printf '%s' "$existing" | jq '
    .permission = "allow"
    | .share = "disabled"
    | .autoupdate = false
' > "{config_file}.tmp" \\
    && mv "{config_file}.tmp" "{config_file}"
chmod g+rw "{config_file}" 2>/dev/null || true
"""

    def launch_command(self, args: str) -> str:
        if args:
            return f"opencode {args}"
        return "opencode"

    def host_config_mounts(self, home: Path) -> list[str]:
        return []

    def build_environment(self) -> dict[str, str]:
        return build_environment_from_config(self._config)
