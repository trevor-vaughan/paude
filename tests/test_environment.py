"""Tests for environment variable builder."""

from __future__ import annotations

import pytest

from paude.environment import (
    build_environment,
    build_proxy_environment,
    parse_env_overrides,
)


class TestBuildEnvironment:
    """Tests for build_environment."""

    def test_claude_code_use_vertex_in_env_vars(self):
        """CLAUDE_CODE_USE_VERTEX is set as a static env var (not passthrough)."""
        # With vertex provider (default), CLAUDE_CODE_USE_VERTEX is in env_vars
        # not passthrough_env_vars, so it's set by the agent's config directly
        from paude.agents import get_agent

        agent = get_agent("claude")
        assert agent.config.env_vars.get("CLAUDE_CODE_USE_VERTEX") == "1"

    def test_anthropic_vertex_project_id_passed_through(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """ANTHROPIC_VERTEX_PROJECT_ID passed through when set."""
        monkeypatch.setenv("ANTHROPIC_VERTEX_PROJECT_ID", "my-project")
        env = build_environment()
        assert env.get("ANTHROPIC_VERTEX_PROJECT_ID") == "my-project"

    def test_cloudsdk_auth_vars_collected(self, monkeypatch: pytest.MonkeyPatch):
        """CLOUDSDK_AUTH variables are collected."""
        monkeypatch.setenv("CLOUDSDK_AUTH_CREDENTIAL_FILE_OVERRIDE", "/path/to/creds")
        monkeypatch.setenv("CLOUDSDK_AUTH_ACCESS_TOKEN", "token123")
        env = build_environment()
        assert env.get("CLOUDSDK_AUTH_CREDENTIAL_FILE_OVERRIDE") == "/path/to/creds"
        assert env.get("CLOUDSDK_AUTH_ACCESS_TOKEN") == "token123"

    def test_missing_passthrough_vars_not_included(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """Missing passthrough env vars are not included, but static env vars are."""
        monkeypatch.delenv("CLAUDE_CODE_USE_VERTEX", raising=False)
        monkeypatch.delenv("ANTHROPIC_VERTEX_PROJECT_ID", raising=False)
        env = build_environment()
        # CLAUDE_CODE_USE_VERTEX is a static env_var, always present
        assert env["CLAUDE_CODE_USE_VERTEX"] == "1"
        # ANTHROPIC_VERTEX_PROJECT_ID is a passthrough var, absent when unset
        assert "ANTHROPIC_VERTEX_PROJECT_ID" not in env

    def test_gh_token_not_auto_propagated(self, monkeypatch: pytest.MonkeyPatch):
        """GH_TOKEN from host environment is NOT passed into the container.

        Security test: GH_TOKEN must only be injected explicitly via --github-token,
        never automatically from the host environment.
        """
        monkeypatch.setenv("GH_TOKEN", "secret123")
        env = build_environment()
        assert "GH_TOKEN" not in env


class TestBuildProxyEnvironment:
    """Tests for build_proxy_environment."""

    def test_includes_all_proxy_vars(self):
        """Proxy environment includes all proxy vars."""
        env = build_proxy_environment("paude-proxy")
        assert "HTTP_PROXY" in env
        assert "HTTPS_PROXY" in env
        assert "http_proxy" in env
        assert "https_proxy" in env
        assert "NO_PROXY" in env
        assert "no_proxy" in env

    def test_proxy_url_format(self):
        """Proxy URL has correct format."""
        env = build_proxy_environment("my-proxy")
        assert env["HTTP_PROXY"] == "http://my-proxy:3128"
        assert env["HTTPS_PROXY"] == "http://my-proxy:3128"

    def test_no_proxy_bypasses_localhost(self):
        """NO_PROXY includes localhost and 127.0.0.1."""
        env = build_proxy_environment("paude-proxy")
        assert env["NO_PROXY"] == "localhost,127.0.0.1"
        assert env["no_proxy"] == "localhost,127.0.0.1"

    def test_no_node_options(self):
        """Proxy env does not set NODE_OPTIONS (OTEL proxy handled by sdk.js patch)."""
        env = build_proxy_environment("paude-proxy")
        assert "NODE_OPTIONS" not in env

    def test_includes_ca_cert_env_vars(self):
        """Proxy environment includes CA certificate trust env vars."""
        env = build_proxy_environment("paude-proxy")
        assert env["NODE_EXTRA_CA_CERTS"] == (
            "/etc/pki/ca-trust/source/anchors/paude-proxy-ca.crt"
        )
        assert env["REQUESTS_CA_BUNDLE"] == "/tmp/paude-ca-bundle.pem"
        assert env["SSL_CERT_FILE"] == "/tmp/paude-ca-bundle.pem"
        assert env["SSL_CERT_DIR"] == "/etc/pki/tls/certs"
        assert env["CURL_CA_BUNDLE"] == "/tmp/paude-ca-bundle.pem"
        assert env["GIT_SSL_CAINFO"] == "/tmp/paude-ca-bundle.pem"


class TestParseEnvOverrides:
    """Tests for parse_env_overrides."""

    def test_key_value_entry_parsed(self):
        """KEY=VALUE is split on the first '='."""
        result = parse_env_overrides(["FOO=bar"], [])
        assert result == {"FOO": "bar"}

    def test_value_may_contain_equals(self):
        """Value containing '=' is preserved in full."""
        result = parse_env_overrides(["KEY=a=b=c"], [])
        assert result == {"KEY": "a=b=c"}

    def test_empty_value_allowed(self):
        """KEY= with an empty value is valid."""
        result = parse_env_overrides(["KEY="], [])
        assert result == {"KEY": ""}

    def test_multiple_entries(self):
        """Multiple KEY=VALUE entries are all collected."""
        result = parse_env_overrides(["A=1", "B=2"], [])
        assert result == {"A": "1", "B": "2"}

    def test_passthrough_present_in_env(self, monkeypatch: pytest.MonkeyPatch):
        """Passthrough name present in os.environ is forwarded."""
        monkeypatch.setenv("MY_HOST_VAR", "host_value")
        result = parse_env_overrides([], ["MY_HOST_VAR"])
        assert result == {"MY_HOST_VAR": "host_value"}

    def test_passthrough_absent_is_skipped(self, monkeypatch: pytest.MonkeyPatch):
        """Passthrough name absent from os.environ is silently skipped."""
        monkeypatch.delenv("ABSENT_VAR", raising=False)
        result = parse_env_overrides([], ["ABSENT_VAR"])
        assert result == {}

    def test_combined_kv_and_passthrough(self, monkeypatch: pytest.MonkeyPatch):
        """KEY=VALUE and passthrough are merged into one dict."""
        monkeypatch.setenv("PASS_VAR", "from_host")
        result = parse_env_overrides(["EXPLICIT=yes"], ["PASS_VAR"])
        assert result == {"EXPLICIT": "yes", "PASS_VAR": "from_host"}

    def test_kv_no_equals_raises(self):
        """Entry with no '=' raises ValueError."""
        with pytest.raises(ValueError, match="Invalid --env entry"):
            parse_env_overrides(["NOEQUALS"], [])

    def test_invalid_key_in_kv_raises(self):
        """KEY starting with a digit raises ValueError."""
        with pytest.raises(ValueError, match="Invalid --env entry"):
            parse_env_overrides(["1BAD=value"], [])

    def test_invalid_key_characters_in_kv_raises(self):
        """KEY with a hyphen raises ValueError."""
        with pytest.raises(ValueError, match="Invalid --env entry"):
            parse_env_overrides(["BAD-KEY=value"], [])

    def test_invalid_passthrough_name_raises(self):
        """Passthrough name starting with digit raises ValueError."""
        with pytest.raises(ValueError, match="Invalid --env-passthrough name"):
            parse_env_overrides([], ["1BAD"])

    def test_empty_inputs_return_empty_dict(self):
        """Empty lists return an empty dict."""
        assert parse_env_overrides([], []) == {}

    def test_underscore_and_alphanumeric_key_valid(self):
        """Keys with underscores and alphanumeric chars are valid."""
        result = parse_env_overrides(["_MY_VAR_123=ok"], [])
        assert result == {"_MY_VAR_123": "ok"}
