#!/bin/bash
# Host ~/.config/paude/startup_scripts runner for the paude entrypoint.
# Sourced by entrypoint-session.sh — not run standalone.
#
# When the user has executable scripts in ~/.config/paude/startup_scripts/
# on the host, paude copies them into /credentials/startup-scripts/ before
# the container starts. This library runs those scripts at session init.
#
# Execution model (mirrors run-parts(8) / /etc/profile.d convention):
#   - Scripts are run in lexicographic filename order. Prefix with 10-, 20-,
#     etc. to control ordering.
#   - Each script must have the executable bit set. Non-executable files are
#     skipped with a warning.
#   - Scripts are executed directly (shebang selects the interpreter); they
#     are NOT sourced, so they cannot mutate the entrypoint's environment.
#   - A non-zero exit code produces a WARN but does not abort the session.
#   - Absence of /credentials/startup-scripts is the default no-op; the
#     function returns 0 immediately when the directory does not exist.

# Run every executable *.sh under /credentials/startup-scripts in
# lexicographic order. Failures warn and continue; the session is unaffected.
#
# The host's ~/.config/paude/startup_scripts/ is delivered here by the config
# sync, which roots its copy at the source dir's basename — so the scripts
# actually land one level down at /credentials/startup-scripts/startup_scripts/.
# We therefore search recursively (not -maxdepth 1) so the scripts are found
# regardless of that nesting; -type f avoids matching a directory named *.sh.
run_startup_scripts() {
    local dir="/credentials/startup-scripts"
    [[ -d "${dir}" ]] || return 0

    local script
    # shellcheck disable=SC2312  # find return codes are informational; sort/done handle EOF correctly
    while IFS= read -r -d '' script; do
        if [[ ! -x "${script}" ]]; then
            echo "  [startup_scripts] Skipping ${script##*/}: not executable" >&2
            continue
        fi
        echo "  [startup_scripts] Running ${script##*/}..."
        local rc=0
        "${script}" || rc=$?
        if [[ "${rc}" -ne 0 ]]; then
            echo "  [startup_scripts] WARN: ${script##*/} exited with status ${rc}" >&2
        fi
    done < <(find "${dir}" -type f -name '*.sh' -print0 | sort -z)
    return 0
}
