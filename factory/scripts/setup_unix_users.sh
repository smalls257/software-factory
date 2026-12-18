#!/usr/bin/env bash
# Creates all per-role agent OS users needed for Unix-user isolation.
#
# Run once on the host machine:
#   sudo bash factory/scripts/setup_unix_users.sh
#
# Roles and their users:
#   agent-factory     — global fallback (FACTORY_ISOLATION=unix_user)
#   agent-coder       — coder role (roles/coder.yaml: unix_user)
#   agent-reviewer    — reviewer role (roles/reviewer.yaml: unix_user)
#   agent-test-writer — test_writer role (roles/test_writer.yaml: unix_user)
#   agent-intake      — tech_analyst role (roles/tech_analyst.yaml: unix_user)
#
# Roster must stay aligned with the unix_user fields in factory/roles/*.yaml
# and the agent users baked into factory/docker/Dockerfile.worker.

set -euo pipefail

CALLING_USER="${SUDO_USER:-$(whoami)}"
SUDOERS_FILE="/etc/sudoers.d/factory-agents"

AGENT_USERS=("agent-factory" "agent-reviewer" "agent-test-writer" "agent-coder" "agent-intake")

# ── Detect OS ──────────────────────────────────────────────────────────────────
if [[ "$(uname)" == "Darwin" ]]; then
    OS="macos"
else
    OS="linux"
fi

_create_user_macos() {
    local user="$1"
    if id "$user" &>/dev/null; then
        echo "✓ User '$user' already exists — skipping"
        return
    fi
    local next_uid
    next_uid=$(dscl . -list /Users UniqueID | awk '{print $2}' | sort -n | tail -1)
    next_uid=$((next_uid + 1))
    dscl . -create "/Users/$user"
    dscl . -create "/Users/$user" UserShell /usr/bin/false
    dscl . -create "/Users/$user" RealName "Software Factory Agent"
    dscl . -create "/Users/$user" UniqueID "$next_uid"
    dscl . -create "/Users/$user" PrimaryGroupID 20   # staff
    dscl . -create "/Users/$user" NFSHomeDirectory /dev/null
    dscl . -create "/Users/$user" Password "*"
    echo "✓ Created user '$user' (UID=$next_uid)"
}

_create_user_linux() {
    local user="$1"
    if id "$user" &>/dev/null; then
        echo "✓ User '$user' already exists — skipping"
        return
    fi
    useradd -r -s /bin/false -d /dev/null "$user"
    echo "✓ Created system user '$user'"
}

# ── 1. Create each agent user ──────────────────────────────────────────────────
for user in "${AGENT_USERS[@]}"; do
    if [[ "$OS" == "macos" ]]; then
        _create_user_macos "$user"
    else
        _create_user_linux "$user"
    fi
done

# ── 2. Sudoers rules ───────────────────────────────────────────────────────────
# One rule per agent user: calling user can run commands AS that agent user.
RULES=""
for user in "${AGENT_USERS[@]}"; do
    RULES+="${CALLING_USER} ALL=(${user}) NOPASSWD: ALL"$'\n'
done
# Allow chown for workspace ownership transfers (macOS/Linux).
RULES+="${CALLING_USER} ALL=(root) NOPASSWD: /usr/sbin/chown, /bin/chown"$'\n'

if [[ -f "$SUDOERS_FILE" ]] && grep -qF "$CALLING_USER" "$SUDOERS_FILE"; then
    echo "✓ Sudoers rules already present in $SUDOERS_FILE — skipping"
else
    echo "$RULES" > "$SUDOERS_FILE"
    chmod 440 "$SUDOERS_FILE"
    visudo -cf "$SUDOERS_FILE"
    echo "✓ Sudoers rules written for $CALLING_USER"
fi

# ── 3. Smoke tests ─────────────────────────────────────────────────────────────
echo ""
echo "Smoke tests:"
for user in "${AGENT_USERS[@]}"; do
    echo -n "  sudo -u $user id: "
    sudo -u "$user" id
done

echo ""
echo "Setup complete."
echo "  Set FACTORY_ISOLATION=unix_user in .env to enable global isolation."
echo "  Per-role isolation (e.g. reviewer) is active automatically via roles/*.yaml."
