# Security hardening: close the 2026-12-17 sweep findings

Source: `reports/security-sweep-2026-12-17.md` (28 findings). Already handled elsewhere:
F-01 (merged, #25), F-07 and F-08 (worker-owned secrets, `docs/plans/worker-owned-secrets.md`,
same branch). This plan closes the rest on branch `feat/worker-owned-secrets` (PR #26), so the
owner reviews once and live-tests once.

## Owner rulings (2026-12-17), these override anything below

- **Deployment model now: local, single operator.** Someone with the laptop already has every
  stored credential, so laptop access is not the threat. The threats are:
  1. **The network**: anyone on the same Wi-Fi/LAN reaching a published port.
  2. **Untrusted input**: a malicious issue/PR prompt-injects an agent, which then acts from
     inside its sandbox (reaching the host, Studio, the databases, GitHub).
  3. **Websites the operator visits**: a page in the operator's browser sending requests to
     `localhost:3000` (CSRF) or reading responses via DNS rebinding.
- **No password login now.** Do not build a login page, password, or session store.
- **Identity seam instead.** Orchestrator and context-service resolve "who is the caller" through
  one interface (`ICallerIdentity` / `caller_identity`) with two principals: **machine** (the worker,
  orchestrator-to-context-service calls; authenticated by the internal API keys, which live only in
  those services' env) and **operator** (a person using Studio). The local implementation grants
  operator to requests that arrive via loopback AND pass the Host/Origin checks. The seam must let
  an AWS deployment plug in load-balancer identity (ALB OIDC / Cognito / corporate SSO) later
  without rewriting callers.
- **nginx holds no keys.** Studio's nginx becomes a plain proxy; it stops injecting
  `ORCHESTRATOR_API_KEY` / `CONTEXT_SERVICE_API_KEY`. Operator requests are authorized by the seam;
  machine-only routes (cycle lease/claim/complete/heartbeat, worker readiness, any internal route)
  accept only the machine principal and refuse operator requests.
- **Later: AWS.** Choices made now must carry over: the worker's `SecretSource` gains an AWS Secrets
  Manager implementation with per-worker IAM roles; machine keys become IAM/service identity. Do
  not add anything that only makes sense locally and would have to be torn out.
- **F-11 (keys in git history) is out of scope** for this loop: the owner revokes the keys; history
  rewrite + force-push to main needs separate explicit approval, before the repo goes public.
- **No live testing during development.** Nothing touches the live model box until the owner approves.

## Required outcome per finding

| Finding | Outcome required |
|---|---|
| F-02 | Every published port binds `127.0.0.1` by default (compose), overridable by an explicit env var documented as unsafe. nginx injects no keys. Identity seam above, with machine-only routes enforced and tested |
| F-17 | Host-header allowlist (localhost names + configured hostnames) on nginx and both services; Origin/Referer check on every state-changing request and on WebSocket/SignalR upgrades; no permissive CORS; tests for a foreign Origin, a rebinding Host, and a missing Origin on POST |
| F-28 | Server-supplied URLs rendered as links must be `http(s)` only; others render as text |
| F-03 | Egress allowlist is host **and port**; the sandbox cannot reach the Docker host's or LAN's other ports (Studio, Postgres, Redis, bridge), including via `host.docker.internal` on Docker Desktop. The model endpoint is allowed only on its exact port. Test that proves an allowlisted host's other ports are refused |
| F-15 | Per-run `local` sandbox mode cannot run untrusted-input runs inside the worker; refuse it for triggered runs or require an explicit operator-only setting, loudly |
| F-20 | Deploy nodes that build/run agent-written images on the host daemon are gated: explicit operator opt-in per project, non-root, no host mounts/socket, resource limits; refuse by default for triggered runs |
| F-21 | Codespaces runs: document the egress trade-off; tunnels into the LAN only to the model endpoint port; scrub covers everything the plan lists |
| F-25 | Compose YAML values escaped correctly (backslash, `$`, quotes, newlines), or generated via a YAML library |
| F-04 | Issue/PR triggers fire only for authors on an allowlist (repo collaborators with write, or an explicit list on the trigger); others are recorded as skipped with the reason. The sandbox GitHub token stays repo-scoped (worker-owned secrets) |
| F-05 | Merge policy is read from the **base** branch (or orchestrator config), never from the agent's branch; an agent edit to the policy file cannot enable auto-merge for its own PR. Test it |
| F-09 | Terminal container: no host network, no read-write source mount (read-only or none), no App key or other secrets in its env, non-root |
| F-14 | Docker socket only where strictly needed; document each remaining mount; use a socket proxy restricting the API (e.g. containers only, no exec/privileged) where feasible |
| F-22 | Container delete only for containers the factory created (label check) |
| F-06 | MCP stdio servers: commands only from an operator-configured allowlist; API callers cannot register arbitrary commands; context-service does not run them as root |
| F-23 | Health-check/probe URLs: block link-local, metadata (169.254.169.254), and loopback/private ranges unless explicitly allowed by operator config |
| F-13 | Agent prompt templates render with Jinja2 `SandboxedEnvironment` (and autoescape where output is markup) |
| F-10 | Local Claude bridge: per-install random token generated at init (no published default), token only in a header (not query string), Origin check, loopback bind |
| F-16 | No default infra passwords: `factory init` generates them; Redis requires auth; orchestrator/Langfuse/etc. bind loopback |
| F-24 | Webhook secret placeholder (`set-me` and empty) refused at startup; remove the static-token alternative or make it loopback-only; add delivery freshness/replay protection |
| F-12 | Generated workflows never interpolate untrusted inputs into `run:` shell; use env vars; least-privilege `permissions:` |
| F-18 | Upgrade known-vulnerable NuGet and Python packages; prove the vulnerable paths are gone (re-run the audit tools) |
| F-19 | Pin images by digest and GitHub Actions by commit SHA; replace `curl | bash` with checksummed downloads; pin installs; set top-level `permissions:` in workflows |
| F-26 | Remove personal paths, usernames, hostnames and agent memory files from tracked files; replace the example key file with an obviously fake one |
| F-27 | `SECURITY.md` + a "Security model" section in getting-started: trust model (the three local threats above), what is and is not protected, how to report issues, the AWS direction |

## Residual risk, open after this work

- **F-06, same-uid trust.** The context-service marks itself non-dumpable before each stdio spawn, so a child
  cannot read `/proc/<ppid>/environ` or the service's memory (proved in a non-root container: readable without
  the call, EACCES with it). PID 1 holds the same environment, so the image runs its own non-dumpable init
  (`src/container_init.py`) instead of docker-init, which a same-uid child could read via `/proc/1/environ`
  (found in review: `init: true` defeated the first fix). An allowlisted command still runs as the service's uid, so a `uvx <package>` runs
  third-party code with everything else that uid can read. Closing that needs stdio discovery moved into the
  worker sandbox; until then the operator allowlist is the control.

## Streams (disjoint ownership; compose edits are per-service blocks, integrator resolves)

1. **Studio access**: F-02, F-17, F-28 (nginx, identity seam in orchestrator + context-service, frontend)
2. **Sandbox network and isolation**: F-03, F-15, F-20, F-21, F-25 (factory/sandbox, agent_workspace, infra/egress-proxy, catalog deploy nodes)
3. **Prompt injection and merge rights**: F-04, F-05 (orchestrator triggers, factory merge_policy/risk scorer)
4. **Orchestrator containers**: F-09, F-14, F-22 (orchestrator Process/Controllers, compose)
5. **Context-service**: F-06, F-23 (mcp_client, routers, probes)
6. **Templates and bridge**: F-13, F-10 (factory templates, scripts/local_claude_bridge.py)
7. **Defaults and webhooks**: F-16, F-24 (compose, `factory init`, orchestrator webhook auth)
8. **Supply chain**: F-18, F-19, F-12 (csproj, pyproject, Dockerfiles, workflows, workflow templates)
9. **Sharing hygiene and docs**: F-26, F-27

Every fix: a test that fails first on an assertion where testable; repo rules in CLAUDE.md; no
weakening of tests or guardrails. The integrator runs every full suite once; a review/fix loop
fixes every finding including minor ones; CI must be green on PR #26. Never merge.
