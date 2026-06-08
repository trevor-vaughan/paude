# Security Model

The container intentionally restricts certain operations:

| Resource | Access | Purpose |
|----------|--------|---------|
| Network | proxy-filtered (Vertex AI, PyPI, GitHub, agent-specific) | Prevents data exfiltration |
| Current directory | read-write | Working files |
| gcloud credentials | injected (Podman secret / oc cp) | Vertex AI auth |
| Agent config | copied in, not mounted | Prevents host config poisoning |
| `~/.gitconfig` | read-only | Git identity |
| SSH keys | not mounted | Prevents git push via SSH |
| GitHub CLI config | not mounted | Prevents cached host credentials |
| `GH_TOKEN` (host) | never propagated | Use `PAUDE_GITHUB_TOKEN` or `--github-token` on start/connect |
| Git credentials | not mounted | Prevents HTTPS git push |

## Verified Attack Vectors

These exfiltration paths have been tested and confirmed blocked:

| Attack Vector | Status | How |
|--------------|--------|-----|
| HTTP/HTTPS exfiltration | Blocked | Internal network has no external DNS; proxy allowlists only approved domains |
| Git push via SSH | Blocked | No `~/.ssh` mounted; DNS resolution fails anyway |
| Git push via HTTPS | Blocked | No credential helpers; no stored credentials; DNS blocked |
| GitHub CLI write ops | Relies on token scope — use a read-only fine-grained PAT | Use read-only PAT via `PAUDE_GITHUB_TOKEN`; host `GH_TOKEN` never propagated |
| Modify cloud credentials | Blocked | Credentials injected via Podman secret (not mounted); read-only inside container |
| Escape container | Blocked | Non-root user; standard Podman isolation |

## When is `--yolo` Safe?

```bash
# SAFE: Network filtered, cannot exfiltrate data
paude create --yolo

# DANGEROUS: Full network access, can send files anywhere
paude create --yolo --allowed-domains all
```

The `--yolo` flag enables autonomous execution (no confirmation prompts). This is safe when network filtering is active because the agent cannot exfiltrate files or secrets even if it reads them.

**Do not combine `--yolo` with `--allowed-domains all`** unless you fully trust the task.

## Workspace Protection

The container has full read-write access to your working directory. **Your protection is git itself.** Push important work to a remote before running in autonomous mode:

```bash
git push origin main
```

If something goes wrong, recovery is a clone away.

## Residual Risks

These risks are accepted by design:

1. **Workspace destruction**: The agent can delete files including `.git`. Mitigation: push to remote before autonomous sessions.
2. **Secrets readable**: `.env` files in workspace are readable. Mitigation: network filtering prevents exfiltration; don't use `--allowed-domains all` with sensitive workspaces.
3. **No audit logging**: Commands executed aren't logged. This is a forensics gap, not a security breach vector.

## Live-mount mode (opt-in)

`--live` is **off by default**. Default sessions retain the strict no-bind-mount model where paude controls all mounts; the agent never sees the host filesystem directly.

When `--live` is passed, the host working directory is bind-mounted into the container at `/pvc/workspace`. This is the single sanctioned exception to paude's "paude controls all mounts" rule. It is only supported on podman + Linux; passing `--live` on Docker, OpenShift, or a non-Linux host is an error.

The network-filtering proxy remains **mandatory** in live mode. Egress control is unchanged — the agent still cannot reach arbitrary network destinations.

### Threat delta in live mode

| Threat | Status | Detail |
|--------|--------|--------|
| Agent reads/writes host workspace | Permitted (by design) | Files are owned by the host UID (`--userns=keep-id`); the agent writes as you, not root |
| Agent reaches host filesystem outside the workspace | Blocked | Only the working directory is bind-mounted |
| Agent accesses the podman socket | Blocked | Socket is not mounted; container cannot manage other containers |
| Privilege escalation | Blocked | Non-root user; standard Podman isolation unchanged |
| Data exfiltration via network | Blocked | Proxy allowlist is unchanged; live mode does not widen egress |

Masked directories (`node_modules`, `.venv`, `target` by default) are isolated per session using named volumes (`paude-mask-<session>-*`) — the agent sees an empty overlay for those paths and cannot read or modify the host copies. Volumes persist across stop/start so the agent's dependency installs survive restarts; they are removed when the session is deleted. Masking is smart: a directory is only shadowed when it already exists on the host or a project marker implies it will be needed (`package.json` → `node_modules`, `Cargo.toml` → `target`, `pyproject.toml`/`setup.py`/`setup.cfg`/`requirements.txt`/`Pipfile` → `.venv`). Use `--live-mask DIR` to force-mask specific directories regardless of the marker check, or `--no-live-mask` to disable masking entirely.

### Multiple directories (`--mount`)

`--mount PATH` (repeatable) bind-mounts one or more arbitrary host directories at `/pvc/workspace/<basename>` and **implies `--live`**. Each mounted directory carries the identical live-bind posture described above — host-owned files via keep-id, the same `:O`/`:ro,z`/`:z` suffix selection (unowned overlay, read-only, read-write), the same per-directory masking, and the mandatory network proxy. The threat delta in the table above applies independently to every mounted directory; no directory outside the explicit `--mount` list is exposed (the current directory is **not** auto-mounted when `--mount` is used). Duplicate in-container names are rejected rather than silently overwriting one bind with another.

Socket mode remains unsupported. Nested container mode is supported as an opt-in; see below.

## Nested container mode (opt-in)

`--nested` is **off by default**. It enables rootless podman-in-podman inside the agent container so the agent can build and run containers as part of its work.

When `--nested` is passed, the host working directory is **not** additionally exposed — the isolation boundary for files is the same as a normal session. It is only supported on podman + Linux; passing `--nested` on Docker, OpenShift, or a non-Linux hosts is an error.

The network-filtering proxy remains **mandatory** in nested mode. Egress control is unchanged.

### Threat delta in nested mode

| Threat | Status | Detail |
|--------|--------|--------|
| Agent builds/runs containers inside the session | Permitted (by design) | The inner podman is rootless; it runs inside the container's user namespace, not as host root |
| Privilege escalation to host root | Blocked | The inner podman is rootless and confined to the container's user namespace — fundamentally different from socket mode, which would expose the host daemon and is why socket mode remains unsupported |
| SELinux confinement | Reduced | `--security-opt label=disable` disables SELinux labels for the container; this is required for nested podman and is the principal isolation trade-off |
| OCI default masks | Reduced | `--security-opt unmask=ALL` removes kernel path masking; required for `/proc` and `/sys` access inside the nested environment |
| Capability surface | Widened | `CAP_SYS_ADMIN` is added; required for user-namespace operations in rootless nested podman |
| Data exfiltration via network | Blocked | Proxy allowlist is unchanged; nested mode does not widen egress |
| Agent reaches host filesystem outside the workspace | Blocked | Only the working directory is mounted; host paths are not exposed |

Use the default mode for routine coding work. Enable `--nested` only when the task explicitly requires building or running containers inside the agent session, and treat the reduced SELinux and masking posture as an accepted trade-off for that capability.

## Host config sync (opt-in)

`--sync-config` is **off by default**. Default sessions sync only `~/.gitconfig`; nothing under `~/.claude` is copied.

When `--sync-config` is passed, paude mirrors your host `~/.claude` customizations (`skills/`, `agents/`, `commands/`, `output-styles/`, `rules/`, `CLAUDE.md`, `statusline-command.sh`) and `~/.claude.json` into the session. These are **copied, never bind-mounted**: the container receives a snapshot and cannot write back to your host configuration. Symlinks are dereferenced during the copy (dangling ones are skipped), so the session never carries host symlinks that could point outside the container. This applies only to agents that use `~/.claude` (Claude family); it is a no-op for other agents.

The copied statusline script is wired into the session's `settings.json` and runs inside the container under the same proxy-filtered network as the agent — it cannot exfiltrate data.

## Cloud credential file passthrough (opt-in)

`--cloud-creds` is **off by default**. Default sessions do not expose any host cloud credentials other than GCP (which is handled by the proxy/secret model).

When `--cloud-creds` is passed, paude copies the following host credential files into the session at fixed paths under `/credentials/`, and rewrites the corresponding env vars so tools inside the container find them:

| Host env var | Container path |
|---|---|
| `AWS_SHARED_CREDENTIALS_FILE` | `/credentials/aws-credentials` |
| `AWS_CONFIG_FILE` | `/credentials/aws-config` |
| `KUBECONFIG` | `/credentials/kubeconfig` |

Only files that are **set and exist** on the host are copied. Unset vars and missing paths are silently skipped. Multi-path `KUBECONFIG` values (colon-separated) are not supported and are skipped. GCP Application Default Credentials (`~/.config/gcloud/application_default_credentials.json`) are not touched here — they are handled by paude's proxy/secret model.

Files are **copied, not bind-mounted**: the container receives a snapshot at session start and cannot write back to the host credential store.

### Threat delta with `--cloud-creds`

| Threat | Status | Detail |
|--------|--------|--------|
| Agent uses real AWS credentials | Permitted (by design) | The agent can call AWS APIs. Only enable if you trust the workload |
| Agent uses real kubeconfig credentials | Permitted (by design) | The agent can call the Kubernetes API. Only enable if you trust the workload |
| Credential files exfiltrated via network | Constrained by proxy allowlist | The proxy still enforces egress filtering; AWS/kube API endpoints must be in the allowed-domains list |
| Host credential files mutated | Blocked | Files are copied in, not bind-mounted; the container cannot modify the host copies |

Use `--cloud-creds` only when the task explicitly requires AWS CLI, kubectl, or similar tools with real credentials, and only in sessions where the workload is trusted.

## Claude subscription auth (opt-in)

`--claude-oauth` is **off by default**. Default sessions use API key auth (`ANTHROPIC_API_KEY`) or Vertex AI credentials, neither of which is affected by this flag.

When `--claude-oauth` is passed, paude uses a proxy-managed credential injection model: the real credentials directory (holding `claude_credentials.json`) is RW-bind-mounted into the **proxy** container only — never the agent container — and `~/.claude/.credentials.json` on the host is a symlink into it so the host's own Claude Code keeps reading the same rotating token. The proxy's `AnthropicOAuthInjector` injects `Authorization: Bearer <token>` on requests to `api.anthropic.com` and `.claude.ai`. The injector does **not** self-refresh; instead the proxy piggybacks on Claude Code's own refresh: when the agent POSTs a token refresh, the proxy rewrites the request with the real refresh token, captures the rotated tokens from the upstream response, writes the rotated single-use refresh token back to the host file, and returns a dummy response to the agent. The agent container receives only a dummy `~/.claude/.credentials.json` placeholder and has no access to the real token. This is only supported on podman + Linux with the `claude` agent; passing it on Docker, OpenShift, non-Linux hosts, or non-claude agents is an error. Paude checks that the credentials file exists before creating the session and errors if it is missing.

`~/.claude.json` (account metadata) is **copied into the agent container, not mounted**: the agent receives a snapshot and cannot write back to the host copy.

`--claude-oauth` implies the `subscription` provider. Specifying an explicit `--provider` alongside `--claude-oauth` is an error.

> **Terms of Service notice**
>
> The injected subscription token must be used **exclusively** to serve Claude Code. The paude session must run only Claude Code; using the token for any other purpose (e.g. calling the Anthropic API from other tools in the session) violates Anthropic's terms of service.
>
> Because of this constraint, enabling `--claude-oauth` (whether by flag or via the `session.claude-oauth` default) requires an explicit acknowledgement: paude exits with an error unless `PAUDE_CLAUDE_OAUTH_ACK=1` is set in the environment. This prevents the feature from being turned on silently.
>
> Paude constrains *where* the token goes — the token is held only in the proxy container and is never exposed to the agent, and the injector is scoped to claude sessions and Anthropic endpoints (`api.anthropic.com`, `.claude.ai`) only. It does **not** constrain *what* the agent asks Anthropic to do at those endpoints. Operators must not run additional tools inside the session that independently call Anthropic's API.

### Threat delta with `--claude-oauth`

| Threat | Status | Detail |
|--------|--------|--------|
| Real OAuth token accessible to the agent | Blocked | The token is held only in the proxy container; the agent receives a dummy placeholder and cannot read or exfiltrate the real token |
| Token injection scoped beyond Anthropic | Blocked | The injector fires only for claude sessions and requests to `api.anthropic.com` / `.claude.ai`; all other traffic is unaffected |
| Agent reaches host filesystem via credential file | Blocked | The real `~/.claude/.credentials.json` is mounted only into the proxy, not the agent container; no host path is exposed to the agent |
| Rotated token lost between sessions | Mitigated | The proxy writes each rotated single-use refresh token back to the host `~/.claude/.credentials.json` immediately after refresh; it is the single source of truth |
| Concurrent token refresh race | Accepted risk | OAuth refresh tokens are single-use. Running host Claude Code and a paude session simultaneously risks a race on `~/.claude/.credentials.json`. Do not run both at the same time |
| `~/.claude.json` mutated by the agent container | Blocked | Account metadata is copied into the agent container, not mounted; the container cannot modify the host copy |
| Data exfiltration via network | Blocked | The network-filtering proxy remains mandatory; egress control is unchanged |
| Privilege escalation | Blocked | Non-root user; standard Podman isolation unchanged |

Use `--claude-oauth` only when you authenticate via a Claude Code subscription (OAuth). API key auth (`ANTHROPIC_API_KEY`) and Vertex AI credentials do not require this flag.

To manually verify the full refresh round-trip end to end (safely, with a throwaway credential), see [Claude OAuth e2e verification](CLAUDE_OAUTH_E2E.md).

## Extra-args relief valve (opt-in, advanced)

`--extra-args` is **off by default**. It appends raw flags directly to the `podman create` command, bypassing paude's curated safety flags. This is an escape hatch for capabilities paude does not expose (e.g. `--cap-add SYS_PTRACE`, `--device /dev/xyz`).

Because it bypasses paude's flag curation, it is gated behind an explicit acknowledgement:

```bash
PAUDE_EXTRA_ARGS_ACK=1 paude create --extra-args "--cap-add SYS_PTRACE" my-project
```

Key properties:

- **Opt-in** — the flag is not accepted unless `PAUDE_EXTRA_ARGS_ACK=1` is set in the environment.
- **podman/docker only** — rejected outright with an error on `--backend openshift`.
- **Composes with other flags** — extra-args are appended after paude's own run_flags (e.g. those added by `--nested`), so both sets of flags reach the container.
- **No validation** — paude does not validate or sanitize the supplied flags. Use only flags you understand. Misconfigured flags can reduce container isolation or cause container creation to fail.

## Unsupported devcontainer Properties (Security)

These properties are ignored for security reasons:
- `mounts` - paude controls mounts
- `runArgs` - paude controls run arguments
- `privileged` - never allowed
- `capAdd` - never allowed
- `forwardPorts` - paude controls networking
- `remoteUser` - paude controls user
