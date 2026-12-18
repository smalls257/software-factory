#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Software Factory — E2E Test Runner
#
# Usage:
#   ./run_e2e.sh [options] [pytest-args...]
#
# Options:
#   --mode stub|live       Agent mode (default: stub). Use 'live' to run
#                          tests that require a real Llama backend.
#   --orchestrator-url URL Base URL for the orchestrator API
#                          (default: http://localhost:5085)
#   --context-url URL      Base URL for the context service
#                          (default: http://localhost:8090)
#   --llama-url URL        Base URL for the llama proxy
#                          (default: http://localhost:8090/llama)
#   --webhook-secret SEC   GitHub webhook secret for signature tests
#   --start-stack          Run docker-compose up -d before testing
#   --no-color             Disable colored output
#   -h, --help             Show this help
#
# Examples:
#   ./run_e2e.sh                          # stub mode, all non-live tests
#   ./run_e2e.sh --mode live              # include Llama + pipeline tests
#   ./run_e2e.sh --mode live -k pipeline  # only pipeline tests
#   ./run_e2e.sh --start-stack --mode live
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# ── Defaults ──────────────────────────────────────────────────────────────────
MODE="stub"
ORCHESTRATOR_URL="http://localhost:5085"
CONTEXT_URL="http://localhost:8090"
LLAMA_URL="http://localhost:8090/llama"
WEBHOOK_SECRET=""
START_STACK=false
COLOR=true
PYTEST_ARGS=("")

# ── Arg parsing ───────────────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
    case "$1" in
        --mode)            MODE="$2";              shift 2 ;;
        --orchestrator-url) ORCHESTRATOR_URL="$2"; shift 2 ;;
        --context-url)     CONTEXT_URL="$2";       shift 2 ;;
        --llama-url)       LLAMA_URL="$2";         shift 2 ;;
        --webhook-secret)  WEBHOOK_SECRET="$2";    shift 2 ;;
        --start-stack)     START_STACK=true;        shift   ;;
        --no-color)        COLOR=false;             shift   ;;
        -h|--help)
            sed -n '/^# Usage/,/^# ─/p' "$0" | grep -v '^# ─'
            exit 0 ;;
        *)                 PYTEST_ARGS+=("$1");    shift   ;;
    esac
done

# ── Color helpers ─────────────────────────────────────────────────────────────
if $COLOR && [ -t 1 ]; then
    RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
    BLUE='\033[0;34m'; BOLD='\033[1m'; RESET='\033[0m'
else
    RED=''; GREEN=''; YELLOW=''; BLUE=''; BOLD=''; RESET=''
fi

info()    { echo -e "${BLUE}ℹ${RESET}  $*"; }
ok()      { echo -e "${GREEN}✓${RESET}  $*"; }
warn()    { echo -e "${YELLOW}⚠${RESET}  $*"; }
err()     { echo -e "${RED}✗${RESET}  $*"; }
section() { echo -e "\n${BOLD}$*${RESET}"; }

# ── Source .env ───────────────────────────────────────────────────────────────
if [[ -f "$SCRIPT_DIR/.env" ]]; then
    set -a
    source "$SCRIPT_DIR/.env"
    set +a
fi

# ── Optionally start docker-compose stack ─────────────────────────────────────
if $START_STACK; then
    section "Starting stack..."
    info "Starting infrastructure (postgres, redis, context-service, qdrant)..."
    docker-compose -f "$REPO_ROOT/docker-compose.yml" up -d 2>&1 | tail -5

    info "Starting Temporal + worker..."
    docker-compose -f "$SCRIPT_DIR/docker-compose.yaml" up -d temporal temporal-postgres temporal-worker 2>&1 | tail -5

    info "Waiting 10s for services to stabilise..."
    sleep 10
fi

# ── Service health checks ─────────────────────────────────────────────────────
section "Checking services..."

SERVICES_OK=true

check_http() {
    local name="$1"; local url="$2"
    if curl -sf --max-time 5 "$url" >/dev/null 2>&1; then
        ok "$name  ($url)"
    else
        err "$name unreachable  ($url)"
        SERVICES_OK=false
    fi
}

check_http "Orchestrator API"  "$ORCHESTRATOR_URL/api/projects"
check_http "Context service"   "$CONTEXT_URL/health"

if [[ "$MODE" == "live" ]]; then
    check_http "Llama proxy"   "$LLAMA_URL/v1/models"
fi

# Warn but don't abort — tests will surface the failures with clearer messages
if [[ "$SERVICES_OK" == "false" ]]; then
    warn "One or more services are unreachable. Tests will likely fail."
    warn "Start the full stack with: ./run_e2e.sh --start-stack"
fi

# ── Find Python ───────────────────────────────────────────────────────────────
if [[ -f "$SCRIPT_DIR/.venv/bin/pytest" ]]; then
    PYTEST="$SCRIPT_DIR/.venv/bin/pytest"
elif command -v pytest &>/dev/null; then
    PYTEST="pytest"
else
    err "pytest not found. Activate your venv or install pytest."
    exit 1
fi

# ── Run tests ─────────────────────────────────────────────────────────────────
section "Running e2e tests (mode=${BOLD}${MODE}${RESET})..."
echo ""

RESULTS_FILE="$(mktemp /tmp/e2e_results_XXXXXX.txt)"
trap "rm -f $RESULTS_FILE" EXIT

export E2E_ORCHESTRATOR_URL="$ORCHESTRATOR_URL"
export E2E_CONTEXT_URL="$CONTEXT_URL"
export E2E_LLAMA_URL="$LLAMA_URL"
export E2E_WEBHOOK_SECRET="$WEBHOOK_SECRET"
export E2E_MODE="$MODE"

set +e
"$PYTEST" \
    "$SCRIPT_DIR/e2e/" \
    --tb=short \
    --no-header \
    -q \
    ${PYTEST_ARGS[@]:+${PYTEST_ARGS[@]}} \
    2>&1 | tee "$RESULTS_FILE"
PYTEST_EXIT=$?
set -e

# ── Summary ───────────────────────────────────────────────────────────────────
section "Summary"

# Extract counts from pytest's final line
SUMMARY_LINE=$(grep -E "^[0-9]+ (passed|failed|error)" "$RESULTS_FILE" | tail -1 || true)
if [[ -n "$SUMMARY_LINE" ]]; then
    if echo "$SUMMARY_LINE" | grep -qE "failed|error"; then
        echo -e "${RED}${SUMMARY_LINE}${RESET}"
    else
        echo -e "${GREEN}${SUMMARY_LINE}${RESET}"
    fi
fi

# Print each failed test with its short error
FAILED_TESTS=$(grep -E "^FAILED " "$RESULTS_FILE" || true)
if [[ -n "$FAILED_TESTS" ]]; then
    echo ""
    echo -e "${RED}Failed tests:${RESET}"
    while IFS= read -r line; do
        echo -e "  ${RED}•${RESET} ${line#FAILED }"
    done <<< "$FAILED_TESTS"

    echo ""
    echo -e "${YELLOW}Tip:${RESET} Re-run a single test with:"
    FIRST_FAILED=$(echo "$FAILED_TESTS" | head -1 | awk '{print $2}' | cut -d':' -f1)
    echo -e "  ./run_e2e.sh --mode $MODE -k \"$(echo "$FAILED_TESTS" | head -1 | awk '{print $2}' | sed 's/.*:://')\""
fi

# Print skipped count if any
SKIPPED=$(grep -oE "[0-9]+ skipped" "$RESULTS_FILE" | tail -1 || true)
if [[ -n "$SKIPPED" ]]; then
    echo ""
    info "$SKIPPED (live_only tests skipped in stub mode — use --mode live to run them)"
fi

echo ""
exit $PYTEST_EXIT
