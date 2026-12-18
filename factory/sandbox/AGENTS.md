# Factory Sandbox Egress — AGENTS.md

`factory/sandbox/` owns **egress allowlist rendering and domain validation**
(`egress_proxy.py`) for the per-run tinyproxy sidecar booted alongside each
sandboxed workspace in `factory/agent_workspace/docker.py`.

## Public Surface

| Function / Constant | Purpose |
|---------------------|---------|
| `DEFAULT_ALLOWLIST` | Default infrastructure hostnames permitted for git clone and package restore. |
| `render_tinyproxy_config(extra_domains) -> str` | Validates entries and renders the tinyproxy configuration with `ConnectPort` lines for 443 plus each entry's port. |
| `render_allowlist(extra_domains) -> str` | Renders anchored POSIX regexes over the proxy's URL view for `host` (web ports 80/443 only) or `host:port` (that exact port) entries. |
| `parse_entry(entry) -> (host, port or None)` | Splits an allowlist entry. |
| `is_valid_domain(domain) -> bool` | True when `domain` is a bare RFC 952/1123 hostname (no wildcards, IPs, or paths). |

## Principles at this Scale

- **Anchor** — Allowed infrastructure hosts and strict hostname validation rules are closed sets named in code.
- **Shield** — Allowlist rendering is pure and decoupled from container orchestration in `agent_workspace/`.
- **Filter** — Callers pass run-specific domain strings and receive rendered tinyproxy configuration text.
- **Buffer** — Rendering and validation are pure string/template functions that run with no Docker daemon or network.
- **Sensor** — Malformed domains (wildcards, raw IPv4 literals, paths) raise `ValueError` immediately before a container boots.
- **Engine** — Anchored regex rendering runs once at sandbox creation time.

## Architectural Rules

| ID | Rule |
|----|------|
| `FACTORY-SANDBOX-R001` | Untrusted user node functions never run inline via `loop.run_in_executor`. |
| `FACTORY-SANDBOX-R002` | Direct `docker run` invocations are banned outside approved container-launch modules. |
| `FACTORY-SANDBOX-R003` | Sandbox-package code uses no raw sockets. Sandbox egress flows exclusively through the tinyproxy sidecar via `HTTP_PROXY`. |
| `FACTORY-SANDBOX-R004` | Direct `"docker", "exec"` invocations live exclusively in `factory/agent_workspace/docker.py`. |

## Testing Rules

- Pure-function unit tests in `factory/tests/sandbox/test_egress_proxy.py` cover default hosts, extra domain merging, anchored suffix-attack prevention, and wildcard/IP rejection.
- No mock-call-count assertions; tests assert observable rendered allowlist output and validation errors.
