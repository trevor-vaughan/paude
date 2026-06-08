# Paude

Run AI coding agents in secure containers. They make commits, you pull them back.

## Supported Agents

| Agent | Flag | Status |
|-------|------|--------|
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | `--agent claude` (default) | Supported |
| [Codex CLI](https://github.com/openai/codex) | `--agent codex` | Supported |
| [Cursor CLI](https://docs.cursor.com/cli) | `--agent cursor` | Supported |
| [Gas City](https://github.com/gastownhall/gascity) | `--agent gascity` | Supported |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli) | `--agent gemini` | Supported |
| [OpenClaw](https://github.com/openclaw/openclaw) | `--agent openclaw` | Supported |
| [opencode](https://github.com/sst/opencode) | `--agent opencode` | Supported |

> Agents are installed automatically inside the container — no local agent installation needed. You just need authentication credentials for your chosen provider.

## Why Paude?

- **Isolated execution**: Your agent runs in a container, not on your host machine
- **Safe autonomous mode**: Enable `--yolo` without fear — the agent can't send your code anywhere
- **Git-based workflow**: The agent commits inside the container, you `git pull` the changes
- **Run anywhere**: Locally with Podman or Docker, remotely via SSH, or on OpenShift

## Demo

[![asciicast](https://asciinema.org/a/7bh955pH5e8YPbyl.svg)](https://asciinema.org/a/7bh955pH5e8YPbyl)

> The demo shows Claude Code, but the workflow is identical with other agents.

## Quick Start

### Prerequisites

**Container runtime**: [Podman](https://podman.io/getting-started/installation) or [Docker](https://docs.docker.com/get-docker/) for local use, or an [OpenShift](docs/OPENSHIFT.md) cluster for remote execution.

**Authentication** — set up credentials for your chosen provider:

<details>
<summary><strong>Google Cloud / Vertex AI</strong> (Claude Code, Gemini CLI, OpenClaw)</summary>

Install the [Google Cloud SDK](https://cloud.google.com/sdk/docs/install), then:

```bash
gcloud auth application-default login
```

Set your project (find the ID in [Google Cloud Console](https://console.cloud.google.com)):

```bash
# Claude Code via Vertex
export CLAUDE_CODE_USE_VERTEX=1
export ANTHROPIC_VERTEX_PROJECT_ID=your-project-id
export GOOGLE_CLOUD_PROJECT=your-project-id

# Gemini CLI / OpenClaw via Vertex
export GOOGLE_CLOUD_PROJECT=your-project-id
```

</details>

<details>
<summary><strong>Anthropic API key</strong> (Claude Code, OpenClaw)</summary>

```bash
export ANTHROPIC_API_KEY=your-api-key
```

For OpenClaw, also pass `--provider anthropic`:

```bash
paude create --agent openclaw --provider anthropic ...
```

</details>

<details>
<summary><strong>OpenAI API key</strong> (Codex CLI, OpenClaw)</summary>

```bash
export OPENAI_API_KEY=your-api-key
paude create --agent openclaw --provider openai ...
```

</details>

<details>
<summary><strong>Cursor</strong></summary>

```bash
agent login  # or set CURSOR_API_KEY=your-api-key
```

> **macOS note**: On Mac hosts, `CURSOR_API_KEY` is the simplest authentication method. Without it, each paude session requires a separate browser-based OAuth login via `agent login` inside the container.

</details>

### Install

```bash
uv tool install paude
```

> **First run**: Paude pulls container images on first use. This takes a few minutes; subsequent runs start immediately.

### Your First Session

```bash
# OpenClaw — browser-based, no local agent install needed
paude create --agent openclaw --allowed-domains "default openclaw" my-project

# Claude Code (default)
cd your-project
paude create --yolo --git my-project

# Codex CLI
paude create --agent codex --yolo --git my-project

# Cursor CLI
paude create --agent cursor --yolo --git my-project

# Gemini CLI
paude create --agent gemini --yolo --git my-project

# Connect to a CLI agent's running session
paude connect my-project

# Pull the agent's commits (use your branch name):
git pull paude-my-project main
```

### Live-mount mode (opt-in, podman + Linux only)

Instead of git-based sync, `--live` bind-mounts your working directory directly into the container. Edits made by the agent appear on your host immediately, owned by your user.

```bash
# Real-time workspace sync; agent edits appear on host as they happen
paude create --live --yolo my-project

# Force-mask extra directories in addition to (or instead of) the smart defaults
paude create --live --live-mask dist --live-mask build my-project

# Disable all masking
paude create --live --no-live-mask my-project
```

Key properties:

- **Opt-in** — default sessions use git sync and have no bind-mounts.
- **podman + Linux only** — errors out on Docker, OpenShift, or non-Linux hosts.
- **Network proxy stays active** — egress filtering is unchanged; the agent cannot exfiltrate data.
- **Smart masking** — `node_modules`, `.venv`, and `target` are shadowed by per-session named volumes (`paude-mask-<session>-*`) when the directory already exists on the host or a project marker implies it (`package.json` → `node_modules`, `Cargo.toml` → `target`, `pyproject.toml`/`setup.py`/`setup.cfg`/`requirements.txt`/`Pipfile` → `.venv`). The agent installs deps into the volume, not onto your host. Volumes persist across stop/start so deps aren't reinstalled each time, and are removed when the session is deleted.
- **`--live-mask DIR`** (repeatable) force-masks exactly the named directories, bypassing the exists-or-marker check. **`--no-live-mask`** disables all masking. If both are given, `--no-live-mask` wins.
- **`--git` is ignored** in live mode (a notice is printed); `paude remote add` is also refused on live sessions.

**You'll know it's working when**: For CLI agents, `paude connect` shows the agent interface and `git pull` brings back commits. For OpenClaw, `paude connect` prints a URL — open it in your browser.

#### Multiple directories with `--mount`

`--mount PATH` live-mounts an arbitrary host directory at `/pvc/workspace/<basename>`. It is repeatable, so you can bring several projects into one session. `--mount` **implies `--live`** and shares the same posture (podman + Linux only, host-owned files, network proxy active, masking, read-only/`--read-only` and unowned-overlay handling per directory).

```bash
# Two projects from anywhere on the host, mounted side by side
paude create --mount ~/work/api --mount ~/work/web my-session

# Same basename in both → disambiguate the in-container name with HOST:CONTAINER
paude create --mount ~/a/src:api --mount ~/b/src:web my-session
```

Key properties:

- **Explicit-only** — when `--mount` is used, the current directory is **not** auto-mounted. List every directory you want.
- **Arbitrary absolute paths** — directories may live anywhere; each appears at `/pvc/workspace/<basename>` (or the explicit `CONTAINER` name).
- **Duplicate names error** — two directories that resolve to the same `/pvc/workspace/<name>` are rejected with a message telling you to use `--mount HOST:CONTAINER` to disambiguate.
- **Per-directory checkpoints** — each mounted directory that is a git repo gets its own `paude-checkpoint/<name>/<timestamp>` tag.

### Nested container mode (opt-in, podman + Linux only)

`--nested` lets the agent build and run containers inside the session using rootless podman-in-podman.

```bash
# Agent can run podman/docker commands inside the session
paude create --nested --yolo my-project
```

Key properties:

- **Opt-in** — default sessions have no nested container capability.
- **podman + Linux only** — errors out on Docker, OpenShift, or non-Linux hosts.
- **Network proxy stays active** — egress filtering is unchanged; the agent cannot exfiltrate data.
- **Reduced isolation** — SELinux labels are disabled, OCI path masks are removed, and `CAP_SYS_ADMIN` is added; see [Security Model](docs/SECURITY.md) for the full threat delta.
- **Inner podman is rootless** — the nested podman runs inside the container's user namespace, not as host root. This is the key distinction from socket mode (which exposes the host daemon), which is why socket mode remains unsupported.

Use default mode for routine work; reach for `--nested` only when the task requires building or running containers inside the agent.

### Extra-args relief valve (opt-in, advanced, podman/docker only)

`--extra-args` appends raw flags to the `podman create` command, bypassing paude's curated flag set. It exists for capabilities paude does not expose (e.g. `--cap-add SYS_PTRACE`, `--device /dev/xyz`). Because it bypasses paude's safety flags, it requires an explicit acknowledgement via the `PAUDE_EXTRA_ARGS_ACK=1` environment variable.

```bash
# Append raw podman flags (must ack the bypass)
PAUDE_EXTRA_ARGS_ACK=1 paude create --extra-args "--cap-add SYS_PTRACE" my-project
```

Key properties:

- **Requires `PAUDE_EXTRA_ARGS_ACK=1`** — paude errors out without it, so the bypass is always intentional.
- **podman/docker only** — rejected on `--backend openshift`.
- **No validation** — flags are passed through verbatim (via `shlex.split`); paude does not inspect or sanitize them. You are responsible for their security implications.
- **Composes with `--nested`** — extra flags are appended after nested mode's own run flags.

See [Security Model](docs/SECURITY.md) for the full threat model.

### Sync host config (opt-in, Claude agents only)

`--sync-config` mirrors your host `~/.claude` customizations into the session so the agent feels like your own setup.

```bash
# Bring your personal skills, agents, commands, and statusline into the session
paude create --sync-config my-project
```

What is copied from the host into the session's `~/.claude`:

- The directories `skills/`, `agents/`, `commands/`, `output-styles/`, `rules/`, and `plugins/`.
- Your personal `CLAUDE.md`, `statusline-command.sh`, and `~/.claude.json`.

Key properties:

- **Opt-in** — default sessions sync only your `~/.gitconfig`, nothing under `~/.claude`.
- **Copied, not bind-mounted** — the session gets a snapshot; the container cannot modify your host configuration.
- **Symlinks are dereferenced** — entries that are symlinks (e.g. plugin checkouts) are copied as plain files; dangling symlinks are skipped rather than aborting the copy.
- **Statusline is wired up** — if `statusline-command.sh` is present, it is made executable and registered in the session's `settings.json`.
- **Claude agents only** — applies to agents that store config under `~/.claude`; it is a no-op for other agents.
- **Re-applied on every connect** — update your host config and reconnect to refresh the snapshot.

### Claude plugins (opt-in, Claude agents only)

Two independent tiers bring claude plugins into a session. Both are off by default — a plain `paude create` installs no plugins and copies none.

```bash
# Install named marketplace plugins inside the session (repeatable)
paude create --plugin owner/repo --plugin another-plugin my-project

# Bring your host ~/.claude/plugins along (rides on --sync-config)
paude create --sync-config my-project

# Combine: host plugins take precedence over marketplace installs
paude create --sync-config --plugin owner/repo my-project
```

How the tiers resolve (lowest precedence first):

- **Marketplace plugins** named with `--plugin <name>` are installed in-container with `claude plugin install`. Each name is **validated** (`^[A-Za-z0-9/_-]+$`); an invalid name is skipped with a warning and never reaches the CLI. Already-installed plugins are skipped, and a failed install warns without aborting the session.
- **Host plugins** copied via `--sync-config` are reconciled last and **take precedence**. Their embedded host filesystem paths are rewritten to the container's plugin directory.

After both tiers settle, `enabledPlugins` in the session's `settings.json` is synced from the installed plugin set.

### Startup scripts (opt-in, all agents)

Place executable shell scripts in `~/.config/paude/startup_scripts/` on the host and they run inside the container at session init — after agent install and config restore, immediately before the agent launches.

```bash
mkdir -p ~/.config/paude/startup_scripts
cat > ~/.config/paude/startup_scripts/10-tools.sh <<'EOF'
#!/bin/bash
pip install httpie
EOF
chmod +x ~/.config/paude/startup_scripts/10-tools.sh
```

Key properties:

- **Opt-in by directory presence** — no flag needed. Create the directory to enable; remove it to disable.
- **Lexicographic order** — prefix scripts with `10-`, `20-`, etc. to control ordering.
- **Executable bit required** — scripts without the executable bit are skipped with a warning.
- **Failures warn, never abort** — a non-zero exit from a script logs a `WARN` and moves on; the session always starts.
- **All agents** — runs regardless of which agent (`--agent`) the session uses.
- **Re-applied on every new session** — scripts run each time a fresh tmux session is created, not on reconnect.

### Cloud credential files (opt-in, podman/docker)

`--cloud-creds` copies host AWS and Kubernetes credential files into the session so tools like the AWS CLI and `kubectl` work without manual configuration.

```bash
# Make AWS credentials and kubeconfig available inside the session
paude create --cloud-creds my-project
```

What is copied when the corresponding host env var is set and the file exists:

| Host env var | Copied to (in container) |
|---|---|
| `AWS_SHARED_CREDENTIALS_FILE` | `/credentials/aws-credentials` |
| `AWS_CONFIG_FILE` | `/credentials/aws-config` |
| `KUBECONFIG` | `/credentials/kubeconfig` |

The env vars inside the container are rewritten to point at the fixed container paths, so `aws` and `kubectl` find them automatically.

Key properties:

- **Opt-in** — off by default. Only enable when the session needs real cloud credentials.
- **Copied, not bind-mounted** — the container receives a snapshot; the container cannot modify your host credential files.
- **Only existing files are copied** — if a var is unset or the file is missing, it is silently skipped.
- **Multi-path KUBECONFIG not supported** — colon-separated `KUBECONFIG` values are skipped; merge your kubeconfigs into a single file first.
- **GCP credentials are unaffected** — GCP Application Default Credentials are handled by paude's proxy/secret model, not this flag.
- **Re-applied on every start/connect** — the snapshot is refreshed each time the session starts or you reconnect.

See [Security Model](docs/SECURITY.md#cloud-credential-file-passthrough-opt-in) for the threat model.

### Claude subscription auth (opt-in, Claude + podman + Linux only)

If you authenticate Claude Code with a paid subscription (OAuth) rather than an API key, use `--claude-oauth` to have the session use your subscription via proxy-managed token injection.

```bash
# Use your Claude subscription inside the session (ToS-gated, see below)
PAUDE_CLAUDE_OAUTH_ACK=1 paude create --claude-oauth my-project
```

Prerequisites: you must have signed in to Claude Code on the host first (so `~/.claude/.credentials.json` exists). Paude checks for this file at session creation time and errors if it is missing.

> **Terms of Service** — a Claude *subscription* token may be used only to serve Claude Code. Enabling `--claude-oauth` therefore requires `PAUDE_CLAUDE_OAUTH_ACK=1` in the environment (paude errors otherwise), so the feature can never be turned on silently. Do not run other tools that call Anthropic's API inside the session. See [Security Model](docs/SECURITY.md#claude-subscription-auth-opt-in).

Key properties:

- **Opt-in** — off by default; only needed for OAuth/subscription auth. API key auth (`ANTHROPIC_API_KEY`) does not require this flag.
- **claude + podman + Linux only** — errors out on other agents, Docker, OpenShift, or non-Linux hosts.
- **Proxy holds the real token; agent sees a dummy** — the real credentials directory from the host is RW-bind-mounted into the **proxy** container only (with `~/.claude/.credentials.json` symlinked into it). The proxy's OAuth injector injects `Authorization: Bearer` on requests to `api.anthropic.com` and `.claude.ai`, and piggybacks on Claude Code's own token refresh — rewriting the agent's refresh request with the real refresh token and writing the rotated single-use token back to the host file. The agent container receives only a dummy `~/.claude/.credentials.json` placeholder — it never holds the real token and cannot exfiltrate it.
- **`--provider subscription` is implied** — `--claude-oauth` selects the `subscription` provider automatically. Specifying an explicit `--provider` alongside `--claude-oauth` is an error.
- **`~/.claude.json` is copied** — account metadata is copied into the agent session (not mounted), so the container cannot modify the host copy.
- **Network proxy stays active** — egress filtering is unchanged.
- **Do not run concurrent sessions** — OAuth refresh tokens are single-use. Running host Claude Code and a paude session at the same time risks a token-refresh race on the shared `~/.claude/.credentials.json`.
- **Set as a default** — to avoid repeating the flag, add `"claude-oauth": true` to the `session` block in `~/.config/paude/defaults.json`. `PAUDE_CLAUDE_OAUTH_ACK=1` is still required at run time even when enabled this way.

See [Security Model](docs/SECURITY.md#claude-subscription-auth-opt-in) for the threat model.

### Environment Variables

Pass extra environment variables into the container at creation time.

```bash
# Set a variable explicitly (shell expands $X before paude sees it)
paude create --env DEBUG=1 --env LOG_LEVEL=debug my-project

# Forward a host variable by name (silently skipped if unset on the host)
paude create --env-passthrough MY_API_KEY my-project

# Combine both forms; both are repeatable
paude create --env REGION=us-east-1 --env-passthrough SOME_TOKEN my-project
```

Key properties:

- **Off by default** — no `--env` or `--env-passthrough` flags means no change to the container environment.
- **KEY validation** — keys must match `^[A-Za-z_][A-Za-z0-9_]*$`; an invalid key exits with an error before anything is created.
- **Shell expansion is free** — your shell expands `$VAR` or `$(cmd)` in `--env KEY=$VAR` before paude sees the value.
- **`--env-passthrough` is safe when unset** — if the named variable is not in the host environment, it is silently skipped.
- **argv exposure** — `--env KEY=VALUE` values appear briefly in the local `podman create` argv; prefer paude's proxy-managed credential flow for secrets.

### OpenTelemetry Export

Export agent telemetry (metrics, logs, traces) to any OTLP-compatible collector:

```bash
paude create --otel-endpoint http://collector:4318 my-project
```

The endpoint hostname is automatically added to the proxy allowlist and non-standard ports (like 4318) are opened in the proxy. Supported agents: Claude Code, Gemini CLI, OpenClaw. Set `otel-endpoint` in `~/.config/paude/defaults.json` to apply globally.

### Passing a Task

```bash
paude create --yolo my-project -a '-p "refactor the auth module"'
```

Or just start the session and type your request in the agent interface.

### Something Not Working?

Run preflight checks first:

```bash
# Check podman (default) or docker/openshift
paude doctor
paude doctor --backend docker
paude doctor --backend openshift

# Machine-readable output for scripting or CI
paude doctor --json
```

Each check prints `[PASS]`, `[WARN]`, or `[FAIL]` with a fix hint when relevant. The command exits non-zero if any check fails, making it safe to use in scripts.

Other diagnostics:

- Run `paude --help` for all options and examples
- Run `paude list` to check session status
- Use `paude create --dry-run` to verify configuration
- Use `paude start -v` for verbose output (shows sync progress)
- Check credentials: `gcloud auth application-default print-access-token` (Vertex/Gemini) or verify your API key is exported

---

**Learn more**:
- [Session Management](docs/SESSIONS.md) — commands, lifecycle, code sync
- [Configuration](docs/CONFIGURATION.md) — defaults, network domains, GitHub CLI, custom environments
- [Security Model](docs/SECURITY.md) — attack vectors, `--yolo` safety, residual risks
- [Orchestration](docs/ORCHESTRATION.md) — fire-and-forget workflow, harvest, PRs
- [Remote Hosts & Docker](docs/REMOTE.md) — SSH remotes, Docker backend, GPU passthrough
- [OpenShift Backend](docs/OPENSHIFT.md) — remote execution on Kubernetes

## How It Works

```
Your Machine                    Container
    |                              |
    |-- git push ----------------▶ |  Agent works here
    |                              |  (network-filtered)
    ◀-- git pull -----------------|
    |                              |
```

- **Git is the sync mechanism** — your local files stay untouched until you pull
- **`--yolo` is safe** because network filtering blocks the agent from sending data to arbitrary URLs
- The agent can only reach its API (e.g., Vertex AI) and package registries (e.g., PyPI) by default

## Updating the Agent

The agent CLI (e.g. Claude Code) and its LLM tooling are installed into a thin
runtime layer on top of paude's base image. To pull the latest agent release
without rebuilding the heavy base image:

```bash
paude update                      # refresh the default (Claude) runtime layer
paude update --agent gemini       # refresh a specific agent's runtime layer
```

`paude update` re-runs only the agent-install layer, so it is much faster than
a full rebuild. New sessions created afterward use the refreshed layer; existing
sessions can adopt it with `paude upgrade NAME --rebuild`.

## Install from Source

```bash
git clone https://github.com/bbrowning/paude
cd paude
uv venv --python 3.12 --seed
source .venv/bin/activate
pip install -e .
```

### Requirements

- Python 3.11+ (for the Python package)
- [Podman](https://podman.io/getting-started/installation) or [Docker](https://docs.docker.com/get-docker/) (for local backend)
- OpenShift CLI `oc` (for OpenShift backend)
- Auth credentials for your provider (Google Cloud SDK, API key, etc.)

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, testing, and release instructions.

## License

MIT
