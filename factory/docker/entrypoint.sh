#!/bin/bash
set -euo pipefail

# ── Merge host Claude Code config into the container ───────────────────
# The host's ~/.claude.json is mounted read-only as ~/.claude.host.json.
HOST_CONFIG="$HOME/.claude.host.json"
DEST_CONFIG="$HOME/.claude.json"
if [[ -f "$HOST_CONFIG" ]]; then
    CONFIG_KEYS="oauthAccount hasSeenTasksHint userID hasCompletedOnboarding lastOnboardingVersion subscriptionNoticeCount hasAvailableSubscription s1mAccessCache"
    JQ_EXPR=""
    for key in $CONFIG_KEYS; do
        [[ -n "$JQ_EXPR" ]] && JQ_EXPR="$JQ_EXPR, "
        JQ_EXPR="$JQ_EXPR\"$key\": .$key"
    done
    MERGED=$(jq -c "{$JQ_EXPR, \"bypassPermissionsModeAccepted\": true}" "$HOST_CONFIG" 2>/dev/null || true)
    if [[ -n "$MERGED" && "$MERGED" != "null" && "$MERGED" != "{}" ]]; then
        if [[ -f "$DEST_CONFIG" ]]; then
            jq ". * $MERGED" "$DEST_CONFIG" > "${DEST_CONFIG}.tmp" && mv "${DEST_CONFIG}.tmp" "$DEST_CONFIG"
        else
            echo "$MERGED" | jq . > "$DEST_CONFIG"
        fi
    fi
fi

# ── Write PI config from env vars (conversation agent mode) ──────────
# PI reads SYSTEM.md from ~/.pi/ as the system prompt.
# MCP server config is written to ~/.pi/mcp.json so pi-mcp-adapter bridges it.
if [[ -n "${PI_SYSTEM_PROMPT:-}" ]]; then
    mkdir -p "${HOME}/.pi"
    printf '%s' "$PI_SYSTEM_PROMPT" > "${HOME}/.pi/SYSTEM.md"
fi
if [[ -n "${PI_MCP_JSON:-}" ]]; then
    mkdir -p "${HOME}/.pi"
    printf '%s' "$PI_MCP_JSON" > "${HOME}/.pi/mcp.json"
    # Warm pi-mcp-adapter's metadata cache so direct MCP tools are available
    # from the very first turn (without a cache PI only exposes the generic
    # 'mcp' gateway tool and the model can't see individual tool schemas).
    # Not optional: a tool server that cannot start must stop the agent here, with its reason.
    python3 /warm_mcp_cache.py 2>&1 | sed 's/^/[mcp-cache] /' >&2
fi

# ── Write GitHub App PEM from env (avoids host-path volume mount issues) ─────
# The orchestrator reads the PEM from its own filesystem and passes it inline
# rather than mounting a host path that Docker Desktop cannot resolve.
if [[ -n "${GITHUB_APP_PRIVATE_KEY:-}" ]]; then
    printf '%s' "$GITHUB_APP_PRIVATE_KEY" > /tmp/github-app.pem
    chmod 600 /tmp/github-app.pem
fi

# ── Clone repo if requested ───────────────────────────────────────────
if [[ -n "${REPO_URL:-}" ]]; then
    CLONE_FILTER="${FACTORY_CLONE_FILTER:---filter=blob:none}"
    echo "Cloning ${REPO_URL} (filter: ${CLONE_FILTER:-none}) ..."
    # Without this git PROMPTS for a username when credentials are missing, and
    # with no TTY that blocks until the host's 120s clone timeout fires. The
    # operator then sees "Clone timed out" — which says nothing about the actual
    # cause. Fail immediately with git's real error instead.
    export GIT_TERMINAL_PROMPT=0
    if [[ -n "${GITHUB_TOKEN:-}" ]]; then
        # x-access-token: is required. Embedding the token alone as
        # "https://<token>@github.com" makes git read it as a USERNAME and then
        # prompt for a password — which hangs, or fails outright on newer git.
        # GitHub App installation tokens (ghs_*) are documented to be passed as
        # the password with this fixed username.
        AUTH_URL="${REPO_URL/https:\/\//https:\/\/x-access-token:${GITHUB_TOKEN}@}"
    else
        echo "WARNING: GITHUB_TOKEN is empty — clone will fail for a private repo" >&2
        AUTH_URL="${REPO_URL}"
    fi
    # CLONE_FILTER is a single git flag (e.g. --filter=blob:none) or empty for
    # a full clone. Intentional word-split so the empty case contributes zero
    # args; do not quote.
    # shellcheck disable=SC2086
    git clone ${CLONE_FILTER} "${AUTH_URL}" /workspace/repo
    # Inside .git, so the clone-finished marker is never committed (agent_workspace/docker.py CLONE_SENTINEL).
    touch /workspace/repo/.git/factory-cloned
fi

exec "$@"
