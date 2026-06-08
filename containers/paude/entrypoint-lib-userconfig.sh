#!/bin/bash
# Host ~/.claude user-config restore for the paude entrypoint.
# Sourced by entrypoint-session.sh — not run standalone.
#
# When `paude create --sync-config` is used, the host's ~/.claude
# customizations are copied into /credentials/user-config/ by the backend
# (copied, never bind-mounted, so the container cannot mutate host config).
# This library restores that snapshot into the container's ~/.claude.
#
# Must run AFTER persist_agent_config so that ~/.claude is the writable,
# PVC-backed config dir and ~/.claude.json (or its symlink) already exists.

# Restore host ~/.claude customizations from the user-config staging area.
restore_user_config() {
    local staging="/credentials/user-config"
    if [[ ! -d "$staging" ]]; then
        return 0
    fi

    local claude_dir="$HOME/$AGENT_CONFIG_DIR"
    mkdir -p "$claude_dir" 2>/dev/null || true

    # Extension directories: replace any same-named dir so removed/renamed
    # host files do not linger across reconnects, then copy the snapshot in.
    local d
    for d in skills agents commands output-styles rules plugins; do
        if [[ -d "$staging/$d" ]]; then
            rm -rf "${claude_dir:?}/$d" 2>/dev/null || true
            cp -R "$staging/$d" "$claude_dir/$d" 2>/dev/null || true
        fi
    done

    # Personal user-level instructions.
    if [[ -f "$staging/CLAUDE.md" ]]; then
        cp -f "$staging/CLAUDE.md" "$claude_dir/CLAUDE.md" 2>/dev/null || true
    fi

    # Account metadata / UI state. Resolve symlink target so we write to the
    # PVC-backed file rather than replacing the link with a regular file.
    if [[ -f "$staging/.claude.json" ]]; then
        local home_json="$HOME/$AGENT_CONFIG_FILE"
        local target_json="$home_json"
        if [[ -L "$home_json" ]]; then
            target_json="$(readlink -f "$home_json" 2>/dev/null || echo "$home_json")"
        fi
        cp -f "$staging/.claude.json" "$target_json" 2>/dev/null || true
        chmod g+rw "$target_json" 2>/dev/null || true
    fi

    # Custom status bar command: copy, make executable, and wire it into
    # settings.json so the agent picks it up.
    if [[ -f "$staging/statusline-command.sh" ]]; then
        local statusline="$claude_dir/statusline-command.sh"
        cp -f "$staging/statusline-command.sh" "$statusline" 2>/dev/null || true
        chmod +x "$statusline" 2>/dev/null || true
        _wire_statusline "$claude_dir" "$statusline"
    fi
}

# Wire the statusline command into ~/.claude/settings.json via jq, preserving
# any existing settings. Best-effort: a malformed or missing jq is non-fatal.
_wire_statusline() {
    local claude_dir="$1"
    local statusline="$2"
    local settings="$claude_dir/settings.json"

    command -v jq >/dev/null 2>&1 || return 0

    local tmp="${settings}.tmp"
    if [[ -f "$settings" ]]; then
        jq --arg cmd "$statusline" \
            '.statusLine = {"type": "command", "command": $cmd}' \
            "$settings" >"$tmp" 2>/dev/null &&
            mv -f "$tmp" "$settings" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true
    else
        jq -n --arg cmd "$statusline" \
            '{statusLine: {"type": "command", "command": $cmd}}' \
            >"$settings" 2>/dev/null || true
    fi
    chmod g+rw "$settings" 2>/dev/null || true
}
