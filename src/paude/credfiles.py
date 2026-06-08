"""Cloud SDK credential-file passthrough (opt-in via --cloud-creds)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# host env var -> container path (under /credentials). GCP ADC excluded
# (handled by paude's proxy/secret model).
#
# Note: KUBECONFIG supports colon-separated multi-file paths. Only single-file
# values are handled here; multi-path values are skipped (see resolve_credfiles).
CREDFILE_SPECS: dict[str, str] = {
    "AWS_SHARED_CREDENTIALS_FILE": "/credentials/aws-credentials",
    "AWS_CONFIG_FILE": "/credentials/aws-config",
    "KUBECONFIG": "/credentials/kubeconfig",
}


@dataclass(frozen=True)
class CredFile:
    env_var: str
    host_path: Path
    container_path: str


def resolve_credfiles(environ: dict[str, str] | None = None) -> list[CredFile]:
    """Return the credfiles whose env var is set and whose file exists on host.

    KUBECONFIG values containing os.pathsep (colon-separated multi-path) are
    skipped; only single-file KUBECONFIG is supported.
    """
    env = os.environ if environ is None else environ
    out: list[CredFile] = []
    for var, cpath in CREDFILE_SPECS.items():
        raw = env.get(var)
        if not raw:
            continue
        # Skip multi-path KUBECONFIG (colon-separated list)
        if os.pathsep in raw:
            continue
        p = Path(raw).expanduser()
        if p.is_file():
            out.append(CredFile(var, p, cpath))
    return out


def credfile_env_overrides(creds: list[CredFile]) -> dict[str, str]:
    """Env rewrites pointing each var at its in-container path."""
    return {c.env_var: c.container_path for c in creds}
