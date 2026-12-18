# Private Ops Starter Repository Template

Copy this directory into a private Git repository to manage your team's Skills, Prompts, Plugins, MCP servers, and observer Loops via Software Factory's Git-backed Artifact Registry.

## Repository Layout

```text
.
├── .mcp.json                        # Read-only AWS ops MCP server definition
├── loops/
│   └── health_check.json            # Observer Loop (check_health_url@1 -> ask_for_help@1)
├── plugins/
│   └── aws-ops/
│       └── plugin.json              # Bundle manifest linking skills, prompts, loops, and MCP
├── prompts/
│   └── aws-incident-triage.md       # Parameterized incident triage prompt
└── skills/
    └── prod-triage/
        └── SKILL.md                 # Production triage checklist skill
```

## Register and Sync with Software Factory

1. Give the context service a read-only GitHub token as `REGISTRY_GITHUB_TOKEN` (the `github_read` auth mode below uses it), and set the
   `aws_readonly_role_arn` secret on the worker that runs the `aws-ops` MCP server: the template names it as `secret://aws_readonly_role_arn`,
   because the registry stores secret names, never plain values on keys it does not list.
2. Register the repository as an artifact source in `context-service`:

```bash
curl -X POST http://localhost:8090/api/sources \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $CONTEXT_SERVICE_API_KEY" \
  -d '{
    "name": "team-aws-ops",
    "kind": "git_repo",
    "repo_url": "https://github.com/<your-org>/<your-private-ops-repo>.git",
    "branch": "main",
    "auth_mode": "github_read"
  }'
```

3. Trigger a sync:

```bash
curl -X POST http://localhost:8090/api/sources/team-aws-ops/sync \
  -H "X-Api-Key: $CONTEXT_SERVICE_API_KEY"
```

After syncing, `prod-triage`, `aws-incident-triage`, `aws-ops`, `aws-ops` MCP server, and `health_check` Loop are available in the Software Factory registries.
