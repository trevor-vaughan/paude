"""Environment variable builder for paude containers."""

from __future__ import annotations

import os
import re

_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_env_overrides(
    env_kv: list[str], passthrough_names: list[str]
) -> dict[str, str]:
    """Build an env dict from --env KEY=VALUE entries and --env-passthrough NAMEs.

    KEY=VALUE entries are parsed on the first '='. Passthrough names pull the
    value from the current process environment (skipped silently if unset).
    Raises ValueError on a malformed KEY.
    """
    out: dict[str, str] = {}
    for item in env_kv:
        key, sep, value = item.partition("=")
        if not sep or not _ENV_KEY_RE.match(key):
            raise ValueError(f"Invalid --env entry: {item!r} (expected KEY=VALUE)")
        out[key] = value
    for name in passthrough_names:
        if not _ENV_KEY_RE.match(name):
            raise ValueError(f"Invalid --env-passthrough name: {name!r}")
        if name in os.environ:
            out[name] = os.environ[name]
    return out


def build_environment(agent_name: str = "claude") -> dict[str, str]:
    """Build the environment variables to pass to the container.

    Delegates to the agent's build_environment() method.

    Args:
        agent_name: Agent name to use for environment building.

    Returns:
        Dictionary of environment variables.
    """
    from paude.agents import get_agent

    agent = get_agent(agent_name)
    return agent.build_environment()


_CA_CERT_DIR = "/etc/pki/tls/certs"


def build_proxy_environment(proxy_name: str) -> dict[str, str]:
    """Build environment variables for proxy configuration.

    Includes proxy URL settings and CA certificate trust paths so that
    tools inside the agent container (Node.js, Python requests, curl, etc.)
    trust the paude-proxy MITM CA certificate.

    Args:
        proxy_name: Name of the proxy container.

    Returns:
        Dictionary of proxy environment variables.
    """
    from paude.backends.shared import CA_BUNDLE_PATH, CA_CERT_CONTAINER_PATH

    proxy_url = f"http://{proxy_name}:3128"
    return {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
        "NO_PROXY": "localhost,127.0.0.1",
        "no_proxy": "localhost,127.0.0.1",
        "NODE_EXTRA_CA_CERTS": CA_CERT_CONTAINER_PATH,
        "REQUESTS_CA_BUNDLE": CA_BUNDLE_PATH,
        "SSL_CERT_FILE": CA_BUNDLE_PATH,
        "SSL_CERT_DIR": _CA_CERT_DIR,
        "CURL_CA_BUNDLE": CA_BUNDLE_PATH,
        "GIT_SSL_CAINFO": CA_BUNDLE_PATH,
    }
