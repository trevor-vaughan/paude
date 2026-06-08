#!/bin/bash
# Claude plugin pipeline for the paude entrypoint.
# Sourced by entrypoint-session.sh — not run standalone.
#
# Two opt-in tiers feed the session's claude plugins, lowest precedence first:
#   1. Marketplace plugins named via `paude create --plugin <name>` (repeatable),
#      delivered as comma-separated PAUDE_PLUGINS. Installed with
#      `claude plugin install` (names validated to block argument injection).
#   2. Host plugins copied from ~/.claude/plugins via `--sync-config`. The
#      userconfig restore drops them into ~/.claude/plugins; this lib rewrites
#      the host filesystem paths embedded in installed_plugins.json /
#      known_marketplaces.json to the container's paths. Host entries win.
#
# After both tiers settle, enabledPlugins in settings.json is synced from
# installed_plugins.json via jq (no per-plugin claude process spawn).
#
# No-op when neither PAUDE_PLUGINS nor a restored ~/.claude/plugins is present.
# Must run AFTER restore_user_config (host plugins land) and install_agent
# (the claude CLI exists for marketplace installs).

# Install marketplace plugins listed in PAUDE_PLUGINS (comma-separated).
# Each name is validated against ^[A-Za-z0-9/_-]+$ before reaching the CLI so a
# crafted value cannot inject extra arguments into `claude plugin install`.
# Already-installed plugins are skipped to avoid spawning node on every start.
# Install failures warn and continue — a bad plugin must not abort the session.
_install_marketplace_plugins() {
    local plugin_dir="$1"
    local installed="$plugin_dir/installed_plugins.json"
    local name
    while IFS= read -r name; do
        name="$(echo "$name" | xargs)"
        [[ -z "$name" ]] && continue
        if [[ ! "$name" =~ ^[A-Za-z0-9/_-]+$ ]]; then
            echo "  [plugins] WARNING: ignoring invalid plugin name: $name" >&2
            continue
        fi
        # v2 keys are qualified ("plugin@marketplace"); match exact name or
        # any key starting with "name@" so a re-run does not reinstall.
        if [[ -f "$installed" ]] && jq -e --arg p "$name" \
            '.plugins | has($p) or ([keys[] | select(startswith($p + "@"))] | length > 0)' \
            "$installed" &>/dev/null; then
            echo "  [plugins] $name: already installed."
            continue
        fi
        echo "  [plugins] installing $name..."
        claude plugin install "$name" \
            || echo "  [plugins] WARNING: failed to install $name." >&2
    done < <(echo "${PAUDE_PLUGINS}" | tr ',' '\n')
}

# Rewrite any host filesystem path ending in /.claude/plugins inside a plugin
# JSON file to the container's plugin directory. Uses jq (JSON-aware) rather
# than sed so values that merely contain the substring are not corrupted.
# Best-effort: a malformed or missing file leaves the original untouched.
_rewrite_plugin_paths() {
    local file="$1"
    local plugin_dir="$2"
    [[ -f "$file" ]] || return 0
    local tmp="${file}.tmp"
    jq --arg prefix "$plugin_dir" '
        walk(if type == "string" and test("/.claude/plugins/")
             then sub(".*/.claude/plugins/"; $prefix + "/")
             else . end)
    ' "$file" >"$tmp" 2>/dev/null &&
        mv -f "$tmp" "$file" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true
}

# Sync enabledPlugins in settings.json from installed_plugins.json. Done via jq
# (pure JSON) instead of `claude plugin enable` to avoid a node spawn per
# plugin. Existing enabledPlugins entries are preserved.
_sync_enabled_plugins() {
    local plugin_dir="$1"
    local settings="$2"
    local installed="$plugin_dir/installed_plugins.json"
    [[ -f "$installed" ]] || return 0

    local new_enabled
    new_enabled="$(jq '.plugins | keys | map({(.): true}) | add // {}' \
        "$installed" 2>/dev/null)" || return 0

    local tmp="${settings}.tmp"
    if [[ -f "$settings" ]]; then
        jq --argjson p "$new_enabled" \
            '.enabledPlugins = ($p + (.enabledPlugins // {}))' \
            "$settings" >"$tmp" 2>/dev/null &&
            mv -f "$tmp" "$settings" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true
    else
        jq -n --argjson p "$new_enabled" '{enabledPlugins: $p}' \
            >"$settings" 2>/dev/null || true
    fi
    chmod g+rw "$settings" 2>/dev/null || true
}

# Main entry point. No-op unless PAUDE_PLUGINS is set or host plugins were
# restored into ~/.claude/plugins.
setup_plugins() {
    local claude_dir="$HOME/$AGENT_CONFIG_DIR"
    local plugin_dir="$claude_dir/plugins"
    local settings="$claude_dir/settings.json"

    local have_host_plugins=0
    [[ -f "$plugin_dir/installed_plugins.json" ]] && have_host_plugins=1

    if [[ -z "${PAUDE_PLUGINS:-}" ]] && [[ "$have_host_plugins" -eq 0 ]]; then
        return 0
    fi

    command -v jq >/dev/null 2>&1 || return 0
    mkdir -p "$plugin_dir" 2>/dev/null || true

    # Host plugins copied in carry host filesystem paths — rewrite them to the
    # container's plugin directory before they are used or enabled.
    if [[ "$have_host_plugins" -eq 1 ]]; then
        _rewrite_plugin_paths "$plugin_dir/installed_plugins.json" "$plugin_dir"
        _rewrite_plugin_paths "$plugin_dir/known_marketplaces.json" "$plugin_dir"
    fi

    # Marketplace installs run after the host snapshot is in place so the
    # already-installed check sees host entries and skips duplicates.
    if [[ -n "${PAUDE_PLUGINS:-}" ]] && command -v claude >/dev/null 2>&1; then
        _install_marketplace_plugins "$plugin_dir"
    elif [[ -n "${PAUDE_PLUGINS:-}" ]]; then
        echo "  [plugins] WARNING: claude CLI not found; skipping marketplace installs." >&2
    fi

    _sync_enabled_plugins "$plugin_dir" "$settings"
}
