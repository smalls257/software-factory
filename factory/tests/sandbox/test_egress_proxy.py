"""Pure-function tests for the egress allowlist renderers.

The docker-backed egress-blocking tests that drove the retired sandbox/runtime
twin were removed in PH2 Task 8 (the twin is deleted). The live agent sandbox
now reuses these renderers; end-to-end egress blocking on the live path is
verified on-stack (needs the full compose stack; see the PH2 plan).
"""
import re

import pytest

from factory.sandbox.egress_proxy import render_allowlist, render_tinyproxy_config


def test_render_includes_default_allowlist():
    cfg = render_tinyproxy_config(extra_domains=[])
    # At minimum the config must restrict egress — assert filter mode is on
    assert "FilterDefaultDeny Yes" in cfg


def test_render_default_allowlist_contains_known_hosts():
    # Entries are anchored regexes (`^host$`), not bare tokens — condition 2
    # of the final whole-branch review. Assert on the anchored, escaped form
    # rather than the bare hostname substring.
    out = render_allowlist(extra_domains=[])
    assert r"^(https?://)?api\.github\.com(:(80|443))?(/|$)" in out
    assert r"^(https?://)?pypi\.org(:(80|443))?(/|$)" in out


def test_render_default_allowlist_excludes_context_service():
    # The hardened sandbox must not be able to reach context-service (PH2).
    out = render_allowlist(extra_domains=[])
    assert "context-service" not in out


def test_render_appends_extra_domains():
    # render_allowlist merges extras into the combined allowlist file;
    # render_tinyproxy_config only validates and returns the static template.
    out = render_allowlist(extra_domains=["api.stripe.com"])
    assert r"^(https?://)?api\.stripe\.com(:(80|443))?(/|$)" in out


def _entry_lines(rendered: str) -> list[str]:
    return [line for line in rendered.splitlines() if line]


def _matches_some_entry(rendered: str, url: str) -> bool:
    # Tinyproxy (FilterURLs On) matches each line as an unanchored POSIX regex against the request
    # URL: `host:port` for CONNECT, `http://host[:port]/path` for plain requests. A destination is
    # allowed if ANY entry's regex searches it.
    return any(re.search(line, url) for line in _entry_lines(rendered))


def test_allowlist_entries_are_anchored_against_suffix_attack():
    # Pre-existing hole, sharpened by this branch's _HOSTNAME_RE widening
    # (task 2): an unanchored `github.com` token also matches
    # `github.com.evil.io`. Anchoring must close this for every default host.
    out = render_allowlist(extra_domains=[])
    assert _matches_some_entry(out, "github.com")
    assert not _matches_some_entry(out, "github.com.evil.io")


def test_localhost_entry_does_not_match_attacker_suffix():
    # migration 034 ships the default provider host as `localhost` (no dot),
    # which is exactly the single-label case _HOSTNAME_RE was widened to
    # accept. Unanchored, `localhost` matches `localhost.attacker.example` —
    # the only finding in this branch that fails OPEN on the default config.
    out = render_allowlist(extra_domains=["localhost"])
    assert _matches_some_entry(out, "localhost")
    assert not _matches_some_entry(out, "localhost.attacker.example")


def test_render_rejects_wildcard_domains():
    with pytest.raises(ValueError, match="not a bare hostname"):
        render_tinyproxy_config(extra_domains=["*.evil.com"])


def test_an_allowlisted_host_is_not_reachable_on_other_ports():
    # F-03: host-only matching let the sandbox reach Studio, Postgres and Redis on an allowlisted
    # Docker host or LAN box. Bare entries mean the web ports only.
    out = render_allowlist(extra_domains=["model-host.lan:8089"])
    assert _matches_some_entry(out, "model-host.lan:8089")
    assert _matches_some_entry(out, "http://model-host.lan:8089/v1/chat")
    for refused in ("model-host.lan:3000", "model-host.lan:5432", "http://model-host.lan:3000/api/x",
                    "http://model-host.lan/", "model-host.lan:80", "model-host.lan:80890"):
        assert not _matches_some_entry(out, refused), refused


def test_bare_host_entries_allow_only_the_web_ports():
    out = render_allowlist(extra_domains=[])
    assert _matches_some_entry(out, "github.com:443")
    assert _matches_some_entry(out, "http://github.com/org/repo.git")
    assert not _matches_some_entry(out, "github.com:5432")
    assert not _matches_some_entry(out, "http://github.com:3000/")
    assert not _matches_some_entry(out, "http://github.com@evil.example/")


def test_connect_ports_are_the_tls_port_plus_the_provider_port():
    cfg = render_tinyproxy_config(extra_domains=["model-host.lan:8089"])
    assert "FilterURLs On" in cfg
    ports = re.findall(r"^ConnectPort (\d+)$", cfg, re.MULTILINE)
    assert sorted(ports) == ["443", "8089"]


@pytest.mark.parametrize("entry", ["host:abc", "host:0", "host:70000", "host:"])
def test_render_rejects_malformed_ports(entry):
    with pytest.raises(ValueError, match="invalid port"):
        render_tinyproxy_config(extra_domains=[entry])
