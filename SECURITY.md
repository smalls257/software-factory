# Security

Software Factory runs coding agents against your repositories. This page says what it protects,
what it does not, and how to report a problem. Read "Before you run this" first.

## Before you run this

- **Run it on your own machine, for one operator.** The supported posture today is a local stack
  with a single trusted person using it. It is not yet safe to put on a shared host or a network
  other people can reach.
- **Do not expose port 3000 (the Web UI) or 5085 (the orchestrator).** Anyone who can reach the
  UI can drive the whole factory: start runs, change agents and Loops, and read run output.
  Bind it to loopback or keep it behind a network you control. Do not publish it, port-forward it
  or run it on a coffee-shop network.
- **Three services mount the Docker socket** (orchestrator, `factory-worker`,
  `factory-retention`). Access to that socket is root on the Docker host. Treat any compromise of
  those services as a compromise of the machine.
- **Agents act on untrusted text.** An issue or pull request body is input to an agent that holds
  a GitHub token. A hostile issue can try to steer the agent (prompt injection). Use the factory
  on **private repositories**, or restrict who can open issues and trigger runs on public ones.
- **Keep credentials small.** Prefer a fine-grained token scoped to the repositories you build,
  or GitHub Apps installed on only those repositories. Require reviews and a passing status
  check through branch protection on every branch the factory can merge to, so an agent cannot
  land its own change.
- **Set your own model host.** `LLAMA_CPP_URL` in `.env` has no default on purpose: repository
  content is sent to whatever it names.
- **Keep secrets out of the repository.** `.env`, `factory/.env` and `*.pem` are git-ignored.
  Provider and tool secrets belong in the worker's secrets file (see
  [Secrets](docs/getting-started.md#secrets)); the control plane stores names only.

## Trust model

The threats this project designs against, in order of how likely they are on a laptop:

1. **The network.** Another device on the same Wi-Fi or LAN reaching a published port.
2. **Untrusted input.** A malicious issue or pull request that prompt-injects an agent, which then
   acts from inside its sandbox.
3. **Websites you visit.** A page in your browser sending requests to `localhost:3000`, or reading
   responses by rebinding its DNS name to `127.0.0.1`.

Not a threat in this model: someone who already has your logged-in laptop. They hold every stored
credential anyway.

Callers are either the **machine** (the worker and service-to-service calls, authenticated by
internal API keys that live only in service environments) or an **operator** (a person using
Studio). Machine-only routes refuse operators.

There is no login page and no password, by decision. Identity is resolved through a single seam in
the orchestrator and the context service, so a deployment behind a load balancer with OIDC or
corporate SSO (the planned AWS direction) can supply identity without rewriting callers. Until
then, network placement is your access control.

## What is and is not protected

| Protected | Not protected |
|---|---|
| Each run's agent works in a non-root sandbox with dropped capabilities, a read-only root filesystem and resource limits, on a per-run internal network. | Anything reachable through an allowlisted egress host on the ports the allowlist names; other ports on that host are refused. Helper (Terminal and Copilot) containers do not use the egress proxy, so they keep open egress on their own network; they hold only a 4-hour read-only token for five read routes (it is not refreshed: after it lapses the orchestrator answers 401 with `X-Auth-Failure: tool token expired`, and the helper session must be restarted), and the vector and graph stores publish no host port because they have no password. |
| Secrets are held by the worker and injected per run; the control plane stores names only. | A secret you put in the sandbox is readable by the agent in that sandbox. |
| The orchestrator and context service refuse requests without credentials. | A person or process that can reach port 3000 while the stack is exposed. |
| Database ports bind to `127.0.0.1`, and `factory init` generates a distinct password for every data store. | Postgres, Redis and the Langfuse UI are still published on loopback behind their passwords; on Docker Desktop a helper container can reach them through `host.docker.internal`. |
| MCP stdio servers run only command lines you allowlist (`MCP_STDIO_COMMAND_ALLOWLIST`) with env keys you allowlist (`MCP_STDIO_ENV_ALLOWLIST`, default none). | An allowed stdio server runs as the context service's own uid and can run any code that command fetches (a `uvx <package>` runs third-party code). The service and its container init are non-dumpable, so such a child cannot read `/proc/<ppid>/environ` or its memory, but it can still read anything else the uid can; there is no uid-drop setting (the image has no `CAP_SETUID`). Allowlist only commands you would run inside the service yourself. |

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting on this
repository (Security tab, "Report a vulnerability"). If that is unavailable, contact the
maintainers privately through the address on their GitHub profile.

Include what you found, how to reproduce it, and the version or commit. Please do not include
live credentials. We aim to acknowledge a report within seven days.

Sharing the repository: see [docs/sharing.md](docs/sharing.md). Never publish the working branch; its commits carry the operator's identity.
