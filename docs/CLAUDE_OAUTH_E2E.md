# Manual end-to-end verification: `--claude-oauth` refresh round-trip

Unit tests and the proxy's `oauth_endpoint_canary_test.go` cover the pieces
(matcher, rewrite/persist logic, that the real refresh endpoint exists). They do
**not** exercise the full live loop: a real Claude Code token expiring inside a
session, Claude Code POSTing a refresh, the proxy rewriting it with the real
refresh token, capturing the rotated tokens, and persisting them back through
the dir-mount/symlink so the host keeps working. This runbook does that by hand.

It is a manual procedure on purpose — it rotates a **real, single-use** refresh
token, so it cannot be automated safely in CI.

## ⚠️ Credential safety — read first

`paude create --claude-oauth` runs `prepare_oauth_mount()`, which **relocates**
`~/.claude/.credentials.json` into `~/.config/paude/oauth/claude_credentials.json`
and replaces the original path with a **symlink** into that dir. The proxy then
rotates the token in place. Two ways this can go wrong:

1. **Token rotation is single-use.** If the host's own Claude Code (or a second
   session) refreshes the same token concurrently, one side gets locked out. Do
   not run host Claude Code while this test runs.
2. **A bad state can leave you logged out**, requiring a fresh `claude` login.

Therefore:

- **Use a throwaway / secondary Claude subscription login if you can**, not your
  primary working credential.
- **Back up the credential file before you start** (commands below). The backup
  is your recovery path.
- Do not run any other Claude Code (host or container) against the same account
  for the duration.

## Prerequisites

- Linux host with `podman` (the feature rejects Docker/OpenShift/non-Linux/remote).
- The `claude` agent, logged in on the host so `~/.claude/.credentials.json`
  exists (`claude` once, interactively).
- `PAUDE_CLAUDE_OAUTH_ACK=1` in the environment (the ToS gate; `paude create`
  errors without it).
- A proxy image built from a paude-proxy revision that contains
  `AnthropicOAuthInjector` (the pinned `PAUDE_PROXY_VERSION` in
  `containers/proxy/Dockerfile`).

## 0. Back up the credential (recovery point)

```bash
mkdir -p ~/.cred-backup && chmod 700 ~/.cred-backup
cp -p ~/.claude/.credentials.json ~/.cred-backup/credentials.json.bak
# record the current expiry (epoch millis) for comparison later
python3 -c 'import json;print(json.load(open("'$HOME'/.claude/.credentials.json"))["claudeAiOauth"]["expiresAt"])'
```

To restore at any point: `cp -p ~/.cred-backup/credentials.json.bak ~/.claude/.credentials.json`
(remove the symlink first if one is present: `rm -f ~/.claude/.credentials.json`).

## 1. Create the session

```bash
PAUDE_CLAUDE_OAUTH_ACK=1 paude create --claude-oauth oauth-e2e
```

## 2. Verify the static wiring (no refresh yet)

```bash
# Host path is now a symlink into the dedicated dir:
ls -l ~/.claude/.credentials.json            # -> ~/.config/paude/oauth/claude_credentials.json
ls -ld ~/.config/paude/oauth                 # 0700
ls -l  ~/.config/paude/oauth/claude_credentials.json   # 0600

# Agent container holds ONLY dummy tokens (never the real one):
podman exec paude-oauth-e2e cat /home/paude/.claude/.credentials.json
#   -> accessToken "sk-ant-oat01-paude-proxy-managed", refreshToken "sk-ant-ort01-paude-proxy-managed"

# Proxy container has the real creds dir mounted RW and the env var set:
podman inspect paude-oauth-e2e-proxy --format '{{json .Mounts}}' | grep -o '/data/anthropic'
podman inspect paude-oauth-e2e-proxy --format '{{range .Config.Env}}{{println .}}{{end}}' | grep ANTHROPIC_OAUTH_CREDS_FILE
```

Expected: agent sees dummies; the real token lives only in the proxy mount.

## 3. Verify injection (a real API call succeeds)

Drive one real request from the agent (e.g. `paude connect oauth-e2e` and ask it
a trivial question, or run a one-shot task). A successful model response proves
the proxy is injecting the real bearer token for the dummy one.

## 4. Force and observe a refresh (the point of this test)

Claude Code refreshes when its (dummy, expiry-mirrored) token nears expiry. To
trigger it promptly instead of waiting for the natural expiry, shorten the real
token's expiry **before** creating the session (step 1), so the in-container
dummy mirrors a near-expiry and Claude Code refreshes on first use:

```bash
# On the THROWAWAY credential only. Sets expiresAt to 60s from now.
python3 - <<'PY'
import json,os,time
p=os.path.expanduser("~/.claude/.credentials.json")
d=json.load(open(p)); d["claudeAiOauth"]["expiresAt"]=int(time.time()*1000)+60000
json.dump(d,open(p,"w"))
PY
```

Then (re)create the session and drive a request. Watch the proxy log for the
interception marker (endpoint only — never a token):

```bash
podman logs -f paude-oauth-e2e-proxy | grep -E 'OAUTH_REFRESH|ENABLED'
#   "Anthropic OAuth: ENABLED"  at startup
#   "OAUTH_REFRESH host=console.anthropic.com path=/v1/oauth/token (rewritten; tokens redacted)"  on refresh
```

## 5. Verify the rotation persisted to the host

```bash
# expiresAt must have advanced vs the value recorded in step 0:
python3 -c 'import json;print(json.load(open("'$HOME'/.claude/.credentials.json"))["claudeAiOauth"]["expiresAt"])'
# the agent's stored copy must STILL be the dummy (it never sees the real rotated token):
podman exec paude-oauth-e2e cat /home/paude/.claude/.credentials.json | grep -o 'paude-proxy-managed'
```

Expected: host `expiresAt` advanced (the rotated real token was written through
the symlink); the agent copy is unchanged dummies.

## 6. Verify the host is still healthy, then clean up

```bash
paude delete oauth-e2e
# Host Claude Code should still work with the rotated token:
claude -p 'say ok'
```

## Pass criteria

- [ ] Agent container only ever holds `*-paude-proxy-managed` dummy tokens.
- [ ] Proxy log shows `Anthropic OAuth: ENABLED` and an `OAUTH_REFRESH …` line on refresh, with **no token value** in any log.
- [ ] Host `expiresAt` advanced after the refresh (rotation persisted through the symlink/dir-mount).
- [ ] Host Claude Code still authenticates after the session ends.

If any step leaves credentials in a bad state, restore from
`~/.cred-backup/credentials.json.bak` (step 0) and, if needed, re-run `claude`
to log in fresh.
