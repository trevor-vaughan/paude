#!/bin/bash
# Nested podman-in-podman setup for the paude entrypoint.
# Sourced by entrypoint-session.sh — not run standalone. No-op unless PAUDE_NESTED=1.
#
# File capabilities on newuidmap/newgidmap are granted at build time (as root);
# they ship without setuid or caps, so the inner podman cannot map its userns
# without them. /etc/subuid and /etc/subgid are made group-writable at build time
# so this script (running as group 0) can rewrite them at runtime.
#
# Two things must happen at runtime, because they depend on the live userns:
#   1. /etc/subuid + /etc/subgid expressed in the OUTER container's id space.
#      Inside our keep-id userns only a limited id range exists (not the static
#      100000+ range), so the inner podman's subordinate ids must be derived from
#      /proc/self/{uid,gid}_map, excluding the caller's own id (newuidmap refuses
#      ranges that include the caller).
#   2. Inner storage driver pinned to vfs — overlay/fuse-overlayfs is unreliable
#      inside a nested user namespace. Written to ~/.config/containers so default
#      and live (non-nested) sessions keep faster storage.

# Emit "start length" subordinate-id lines from a /proc/self/*_map file,
# merging mapped ranges and excluding `excluded` (and id 0).
# Usage: _nested_emit_subid_lines <map_file> <excluded_id>
_nested_emit_subid_lines() {
    local map_file="$1" excluded="$2"
    awk -v ex="${excluded}" '
        { lo[NR] = $1; hi[NR] = $1 + $3 - 1; n = NR }
        END {
            for (i = 2; i <= n; i++)
                for (j = i; j > 1 && lo[j-1] > lo[j]; j--) {
                    t = lo[j-1]; lo[j-1] = lo[j]; lo[j] = t
                    t = hi[j-1]; hi[j-1] = hi[j]; hi[j] = t
                }
            mlo = lo[1]; mhi = hi[1]
            for (i = 2; i <= n; i++) {
                if (lo[i] <= mhi + 1) { if (hi[i] > mhi) mhi = hi[i] }
                else { _split(mlo, mhi, ex); mlo = lo[i]; mhi = hi[i] }
            }
            _split(mlo, mhi, ex)
        }
        function _split(l, h, e,    lc, rc) {
            if (l < 1) l = 1
            if (l > h) return
            if (l == h && l == e) return
            if (e < l || e > h) { print l, h - l + 1; return }
            lc = e - l; rc = h - e
            if (lc > 0) print l, lc
            if (rc > 0) print e + 1, rc
        }
    ' "${map_file}"
}

# Rewrite a subid file from the runtime id map. Group-0-writable (chmod at build).
# Usage: _nested_write_subid_file <target> <map_file> <excluded_id> <kind>
_nested_write_subid_file() {
    local target="$1" map_file="$2" excluded_id="$3" kind="$4"
    local lines user_name rendered start length
    lines="$(_nested_emit_subid_lines "${map_file}" "${excluded_id}")"
    if [[ -z "${lines}" ]]; then
        echo "entrypoint-lib-nested: no usable ${kind} range in ${map_file}" >&2
        return 1
    fi
    user_name="$(id -un)"
    rendered=""
    while IFS=' ' read -r start length; do
        [[ -z "${start}" ]] && continue
        rendered="${rendered}${user_name}:${start}:${length}"$'\n'
    done <<<"${lines}"
    printf '%s' "${rendered}" >"${target}"
}

# Main entry point. No-op unless PAUDE_NESTED=1.
setup_nested() {
    if [[ "${PAUDE_NESTED:-}" != "1" ]]; then
        return 0
    fi

    local uid gid
    uid="$(id -u)"
    gid="$(id -g)"
    _nested_write_subid_file /etc/subuid /proc/self/uid_map "${uid}" UID \
        || echo "entrypoint-lib-nested: subuid update failed" >&2
    _nested_write_subid_file /etc/subgid /proc/self/gid_map "${gid}" GID \
        || echo "entrypoint-lib-nested: subgid update failed" >&2

    mkdir -p "${HOME}/.config/containers"
    cat >"${HOME}/.config/containers/storage.conf" <<'EOF'
[storage]
driver = "vfs"
EOF
}
