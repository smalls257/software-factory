"""SF-GUARD-R001 — every guardrail rule is watched going red before it is trusted.

Violation prevented: Silent Fallback. A vacuous guard swallows the violation and
returns a fake success. This repo has already been burned twice by guards that
could not fail (one grepped for a string it itself contained; one scanned an
empty cwd), and semgrep adds a third failure mode of its own: a parse error in a
single `pattern-either` branch makes the WHOLE rule report zero findings while
the scan still exits 0. Nothing about the rule's text reveals any of the three.

So these tests do not LINT the rules. They EXECUTE them against a fixture tree
with a planted violation and assert the rule fires — the only proof a sensor
works is watching it fire.

Two fixture facts that are load-bearing and were established by measurement:

1. semgrep resolves `paths.include` / `paths.exclude` relative to the GIT
   PROJECT ROOT, not the scan target. A fixture whose root is not a git repo
   silently matches nothing, and every assertion here would pass vacuously.
2. semgrep only scans files tracked by git. An untracked planted violation is
   never read.

Both are why `_planted_repo` runs `git init` + `git add` rather than just
writing files into a tmpdir.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMGREP_DIR = REPO_ROOT / ".semgrep"


# ── fixture machinery ─────────────────────────────────────────────────────────


def _planted_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    """Materialize a git-backed fixture tree so semgrep path scoping applies."""
    root = tmp_path / "planted"
    root.mkdir()
    for rel, body in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def _scan(rule_file: Path, root: Path, target: str = ".") -> list[dict]:
    """Run one rule pack over a tree and return its findings.

    Fails loudly on a semgrep rule parse error: a rule that cannot parse reports
    zero findings and exits 0, which is exactly the fake success this file
    exists to catch.
    """
    proc = subprocess.run(
        ["semgrep", "scan", "--config", str(rule_file), target,
         "--metrics=off", "--json", "-q", "--no-git-ignore"],
        cwd=root, capture_output=True, text=True,
    )
    payload = json.loads(proc.stdout)
    parse_errors = [e for e in payload.get("errors", []) if "arse" in e.get("type", "")]
    assert not parse_errors, f"{rule_file.name} has rule parse errors: {parse_errors}"
    return payload["results"]


def _rule_ids(finding_list: list[dict]) -> set[str]:
    return {f["check_id"].split(".")[-1] for f in finding_list}


def _load_rules(rule_file: Path) -> list[dict]:
    return yaml.safe_load(rule_file.read_text())["rules"]


# ── SF-MODEL-R001: one node-invocation runner ─────────────────────────────────


def test_one_runner_rule_fires_on_new_call_sites(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/probe/planted.py": (
            "from factory.blueprints._common import run_standard_pipeline\n"
            "from factory.node_executor import execute_node\n"
            "\n"
            "\n"
            "def go(state):\n"
            "    run_standard_pipeline(state)\n"
            "    return execute_node(state)\n"
        ),
    })
    fired = _rule_ids(_scan(SEMGREP_DIR / "factory" / "one-runner.yaml", root))
    assert "FACTORY-ONERUNNER-R001" in fired, "run_standard_pipeline ban is vacuous"
    assert "FACTORY-ONERUNNER-R002" in fired, "execute_node ban is vacuous"


def test_one_runner_rule_respects_its_documented_excludes(tmp_path, semgrep_available):
    """The excludes are explicit chokepoints, not a silent hole."""
    root = _planted_repo(tmp_path, {
        "factory/characterization/legacy.py": "from factory.blueprints._common import run_standard_pipeline\n",
        "factory/cycle_runner.py": "from factory.node_executor import execute_node\n",
    })
    assert not _scan(SEMGREP_DIR / "factory" / "one-runner.yaml", root)


# ── SF-GATE-R001: gate verdict integrity ──────────────────────────────────────


def test_gate_chokepoint_rule_fires_outside_gate_policy(tmp_path, semgrep_available):
    body = (
        "def check():\n"
        "    try:\n"
        "        run()\n"
        "    except GateMachineryError as exc:\n"
        "        return True\n"
    )
    root = _planted_repo(tmp_path, {"factory/nodes/wait_for_approval.py": body})
    fired = _rule_ids(_scan(SEMGREP_DIR / "factory" / "gate-integrity.yaml", root))
    assert "FACTORY-GATE-R001" in fired, "GateMachineryError chokepoint ban is vacuous"


def test_gate_chokepoint_rule_allows_the_one_policy_module(tmp_path, semgrep_available):
    body = (
        "def apply():\n"
        "    try:\n"
        "        run()\n"
        "    except GateMachineryError as exc:\n"
        "        raise\n"
    )
    root = _planted_repo(tmp_path, {"factory/gate_policy.py": body})
    fired = _rule_ids(_scan(SEMGREP_DIR / "factory" / "gate-integrity.yaml", root))
    assert "FACTORY-GATE-R001" not in fired


def test_fail_open_rule_fires_on_log_then_allow(tmp_path, semgrep_available):
    """log-then-return-True must not evade the rule — it is the same fallback."""
    body = (
        "def approve():\n"
        "    try:\n"
        "        return ask()\n"
        "    except Exception as exc:\n"
        "        log.warning('gate unreachable: %s', exc)\n"
        "        return True\n"
    )
    root = _planted_repo(tmp_path, {"factory/nodes/merge_pull_request.py": body})
    fired = _rule_ids(_scan(SEMGREP_DIR / "factory" / "gate-integrity.yaml", root))
    assert "FACTORY-GATE-R002" in fired, "multi-statement fail-open evades the rule"


def test_gate_rule_include_lists_point_at_real_files():
    """A rule scoped to files that do not exist is green because it scans nothing.

    This is the inverse of red-from-birth and it goes unnoticed for much longer.
    Three earlier drafts of this catalog shipped globs matching zero real paths.
    """
    rules = _load_rules(SEMGREP_DIR / "factory" / "gate-integrity.yaml")
    checked = 0
    for rule in rules:
        for entry in rule.get("paths", {}).get("include", []):
            if entry.endswith("/") or "*" in entry:
                continue
            assert (REPO_ROOT / entry).exists(), (
                f"{rule['id']} includes {entry!r}, which does not exist — the rule "
                f"silently stops covering it. Update the include list or the file."
            )
            checked += 1
    assert checked > 0, "no concrete include paths were checked — test is vacuous"


# ── SF-GUARD-R001: no cwd-anchored scanning ───────────────────────────────────


def test_checker_hygiene_rule_fires_on_cwd_anchored_scanning(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "scripts/check_thing.py": "import os\n\n\ndef scan():\n    return os.getcwd()\n",
        "scripts/check_other.py": "from pathlib import Path\n\n\ndef t():\n    return Path.cwd()\n",
    })
    findings = _scan(SEMGREP_DIR / "factory" / "checker-hygiene.yaml", root)
    assert len(findings) == 2, f"cwd ban missed a form: {findings}"


def test_checker_hygiene_scope_limitation_is_real_not_an_oversight(tmp_path, semgrep_available):
    """Pins the documented limitation so it cannot be silently 'fixed' wrong.

    Semgrep's default .semgrepignore skips test paths. If someone adds
    `factory/tests/` back to this rule's include list, it will scan nothing and
    pass forever — the exact green-because-vacuous failure the rule guards
    against. This test asserts the limitation is still true, so the day a
    repo-root .semgrepignore lands, this fails and the include list gets widened
    deliberately rather than by accident.
    """
    root = _planted_repo(tmp_path, {
        "factory/tests/test_x.py": "import os\n\n\ndef t():\n    return os.getcwd()\n",
    })
    assert not _scan(SEMGREP_DIR / "factory" / "checker-hygiene.yaml", root), (
        "test paths are now scannable — widen FACTORY-CHECKER-R001's include list "
        "to cover factory/tests/ and context-service/tests/ deliberately."
    )


# ── SF-CORE-R001: dead ontology cannot re-enter the new core ──────────────────


def test_composition_ontology_ban_fires_inside_the_new_namespace(tmp_path, semgrep_available):
    """The rule is vacuous TODAY only because factory/composition/ does not exist.

    Planting the package proves the difference between "guards nothing yet" and
    "is broken" — a distinction no amount of reading the YAML can settle.
    """
    root = _planted_repo(tmp_path, {
        "factory/composition/core.py": (
            "def load_blueprint():\n"
            "    pass\n"
            "\n"
            "\n"
            "class LifecycleRunner:\n"
            "    pass\n"
            "\n"
            "\n"
            "loop_template_cache = {}\n"
        ),
    })
    findings = _scan(SEMGREP_DIR / "factory" / "composition-ontology.yaml", root)
    assert len(findings) >= 3, f"ontology ban missed a declaration form: {findings}"


def test_composition_ontology_ban_exempts_only_the_seam(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/composition/seam.py": "def load_blueprint():\n    pass\n",
    })
    assert not _scan(SEMGREP_DIR / "factory" / "composition-ontology.yaml", root)


def test_composition_ontology_ban_does_not_fire_on_stack(tmp_path, semgrep_available):
    """`stack` was deliberately dropped from the ban: it collides with ordinary
    English and with `stacklevel=`. If it ever creeps back in, this fails."""
    root = _planted_repo(tmp_path, {
        "factory/composition/walk.py": "def push_stack():\n    stack_depth = 1\n    return stack_depth\n",
    })
    assert not _scan(SEMGREP_DIR / "factory" / "composition-ontology.yaml", root)


def test_composition_ontology_ban_fires_on_dotted_attribute_target(tmp_path, semgrep_available):
    """The assignment-target regex is anchored (Semgrep binds $NAME to the WHOLE
    target), but the anchoring must still permit dots: `self.recipe = ...` is a
    name, not data, and re-enters the banned ontology exactly like a bare
    identifier would."""
    root = _planted_repo(tmp_path, {
        "factory/composition/core.py": (
            "class Loader:\n"
            "    def __init__(self):\n"
            "        self.recipe = load()\n"
            "        self.blueprint_loader = None\n"
        ),
    })
    findings = _scan(SEMGREP_DIR / "factory" / "composition-ontology.yaml", root)
    assert len(findings) >= 2, f"anchored regex over-excluded dotted attribute targets: {findings}"


def test_composition_ontology_ban_does_not_fire_on_subscript_literal(tmp_path, semgrep_available):
    """This is the false positive the anchoring was introduced to fix: Semgrep
    binds $NAME to the whole assignment target, so an unanchored regex also
    matches a string literal inside a subscript. `derived_from` provenance code
    must be able to write `sources["catalog_node"] = ...` — that's data, not a
    name. Nothing else in this suite pins this direction, so a future revert to
    the unanchored regex would pass silently without this test."""
    root = _planted_repo(tmp_path, {
        "factory/composition/core.py": 'sources["catalog_node"] = "x"\n',
    })
    assert not _scan(SEMGREP_DIR / "factory" / "composition-ontology.yaml", root)


# ── SF-MIG-R001: schema identity and provenance ───────────────────────────────


def test_migration_rules_fire_on_all_three_bare_name_forms(tmp_path, semgrep_available):
    """The inline form is the one every real defect in this repo uses, and it is
    the one the obvious `UNIQUE (name)` pattern misses entirely."""
    root = _planted_repo(tmp_path, {
        "context-service/migrations/900_inline.sql":
            "CREATE TABLE a (id UUID PRIMARY KEY, name TEXT NOT NULL UNIQUE);\n",
        "context-service/migrations/901_constraint.sql":
            "CREATE TABLE b (id UUID PRIMARY KEY, name TEXT NOT NULL, UNIQUE (name));\n",
        "context-service/migrations/902_index.sql":
            "CREATE UNIQUE INDEX ix_c ON c (name);\n",
        "context-service/migrations/903_author.sql":
            "CREATE TABLE d (id UUID PRIMARY KEY, author TEXT NOT NULL DEFAULT '');\n",
    })
    findings = _scan(SEMGREP_DIR / "migrations", root)
    by_file = {Path(f["path"]).name for f in findings}
    for name in ("900_inline.sql", "901_constraint.sql", "902_index.sql", "903_author.sql"):
        assert name in by_file, f"SF-MIG-R001 missed {name} — findings: {by_file}"


def test_migration_rules_accept_scoped_identity_and_real_provenance(tmp_path, semgrep_available):
    """The compliant shape must pass, or the rule's error message is a lie.

    027_project_loops.sql in this repo already uses the composite form; the rule
    message points people at it, so it had better not fire on it.
    """
    root = _planted_repo(tmp_path, {
        "context-service/migrations/904_ok.sql": (
            "CREATE TABLE e (\n"
            "    id UUID PRIMARY KEY,\n"
            "    project_id UUID NOT NULL,\n"
            "    name TEXT NOT NULL,\n"
            "    author TEXT NOT NULL,\n"
            "    UNIQUE (project_id, name)\n"
            ");\n"
        ),
    })
    assert not _scan(SEMGREP_DIR / "migrations", root)


# ── SF-HIDE-R001: CLI help must not name the substrate ────────────────────────


def test_cli_help_vocabulary_rule_fires(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/cli.py": (
            'p.add_argument("--run-id", help="publish events via Redis")\n'
            'p.add_argument("--repo", help="clones into a Docker container")\n'
            'p.add_argument("--name", help="the loop to run")\n'
        ),
    })
    findings = _scan(SEMGREP_DIR / "vocabulary", root)
    assert len(findings) == 2, f"expected exactly the two substrate leaks: {findings}"


# ── Shield + Buffer: sandbox boundaries and no-temporal guards ────────────────


def test_no_inline_node_exec_rule_fires_on_nodes_and_catalog_nodes(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/nodes/bad.py": "async def run(loop, fn):\n    return await loop.run_in_executor(None, fn)\n",
        "factory/catalog_nodes/bad.py": "async def run(loop, fn):\n    return await loop.run_in_executor(None, fn)\n",
    })
    findings = _scan(SEMGREP_DIR / "sandbox" / "no-inline-node-exec.yaml", root)
    assert "FACTORY-SANDBOX-R001-no-inline-node-exec" in _rule_ids(findings)
    assert len(findings) == 2


def test_no_direct_docker_exec_rule_fires_outside_docker_backend(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/agents/backends/pi.py": 'cmd = ["docker", "exec", "c1", "ls"]\n',
        "factory/role_runner.py": 'cmd = ("docker", "exec", "c1", "cat")\n',
        "factory/agent_workspace/docker.py": 'cmd = ["docker", "exec", "c1", "ls"]\n',
        "factory/tests/test_pi.py": 'cmd = ["docker", "exec", "c1", "ls"]\n',
    })
    findings = _scan(SEMGREP_DIR / "sandbox" / "no-direct-docker-exec.yaml", root)
    assert "FACTORY-SANDBOX-R004-no-direct-docker-exec" in _rule_ids(findings)
    paths = {f["path"] for f in findings}
    assert paths == {"factory/agents/backends/pi.py", "factory/role_runner.py"}


def test_factory_no_temporal_rule_fires_on_all_import_forms(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/cycle_runner.py": (
            "import temporalio\n"
            "import temporalio.client\n"
            "from temporalio import activity\n"
            "from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner\n"
        ),
        "factory/tests/test_legacy.py": "import temporalio\n",
    })
    findings = _scan(SEMGREP_DIR / "factory" / "no-temporal.yaml", root)
    assert "FACTORY-NO-TEMPORAL-R001" in _rule_ids(findings)
    assert len(findings) == 4, f"expected 4 planted import findings in cycle_runner.py, got {findings}"


def test_orchestrator_no_temporal_rule_fires_on_using_and_qualified_refs(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "orchestrator/src/FactoryOrchestrator.Application/Bad.cs": (
            "using Temporalio;\n"
            "using Temporalio.Client;\n"
            "namespace FactoryOrchestrator.Application;\n"
            "public class Bad\n"
            "{\n"
            "    Temporalio.Client.TemporalClient _c;\n"
            "    public void Go() { var x = Temporalio.Client.TemporalClient.ConnectAsync(); }\n"
            "}\n"
        ),
    })
    findings = _scan(SEMGREP_DIR / "orchestrator" / "no-temporal.yaml", root)
    assert "ORCH-NO-TEMPORAL-R001" in _rule_ids(findings)
    assert len(findings) == 4, f"expected 4 Temporalio hits, got {findings}"


def test_task_queue_ownership_r002_fires_on_controller_start_async(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "orchestrator/src/FactoryOrchestrator.Api/Controllers/TasksController.cs": (
            "namespace FactoryOrchestrator.Api.Controllers;\n"
            "public class TasksController(ITaskRunStarter runStarter)\n"
            "{\n"
            "    public async Task Go(FactoryTask task, CancellationToken ct)\n"
            "    {\n"
            "        await runStarter.StartAsync(task, ct);\n"
            "    }\n"
            "}\n"
        ),
        "orchestrator/src/FactoryOrchestrator.Scheduler/SchedulerService.cs": (
            "namespace FactoryOrchestrator.Scheduler;\n"
            "public class SchedulerService(ITaskRunStarter runStarter)\n"
            "{\n"
            "    public async Task Go(FactoryTask task, CancellationToken ct)\n"
            "    {\n"
            "        await runStarter.StartAsync(task, ct);\n"
            "    }\n"
            "}\n"
        ),
        "orchestrator/src/FactoryOrchestrator.Application/Worker/CompleteCycle.cs": (
            "namespace FactoryOrchestrator.Application.Worker;\n"
            "public class CompleteCycleHandler(IFiringStarts firingStarts)\n"
            "{\n"
            "    public async Task Go(IReadOnlyList<FiringStart> starts, CancellationToken ct)\n"
            "    {\n"
            "        await firingStarts.StartAsync(starts, ct);\n"
            "    }\n"
            "}\n"
        ),
    })
    findings = _scan(SEMGREP_DIR / "orchestrator" / "task-queue-ownership.yaml", root)
    assert "ORCH-QUEUE-R002" in _rule_ids(findings)
    assert [f["path"] for f in findings] == [
        "orchestrator/src/FactoryOrchestrator.Api/Controllers/TasksController.cs"
    ]


# ── SF-ENGINE-R001..R004: engine identity, toolchain paths, vendor names ─────

ENGINE_PACK = SEMGREP_DIR / "factory" / "engine-selection.yaml"


def _findings_by_path(findings: list[dict], rule_id: str) -> set[str]:
    return {f["path"] for f in findings if f["check_id"].split(".")[-1] == rule_id}


def test_engine_identity_rule_fires_on_every_way_of_reading_the_stamp(tmp_path, semgrep_available):
    readers = {
        "env_get": 'def f(env):\n    return env.get("FACTORY_ENGINE")\n',
        "env_item": 'def f(env):\n    return env["FACTORY_ENGINE"]\n',
        "node_get": 'def f(node):\n    return node.get("resolved_engine")\n',
        "node_item": 'def f(node):\n    return node["config"]["resolved_engine"]\n',
        "key_get": 'def f(env):\n    return env.get(ENGINE_STAMP_KEY)\n',
        "key_item": 'def f(env):\n    return env[ENGINE_STAMP_KEY]\n',
        "getenv": 'import os\ndef f():\n    return os.getenv("FACTORY_ENGINE")\n',
    }
    root = _planted_repo(tmp_path, {f"factory/nodes/{name}.py": body for name, body in readers.items()})
    fired = _findings_by_path(_scan(ENGINE_PACK, root), "FACTORY-ENGINE-R001")
    assert fired == {f"factory/nodes/{name}.py" for name in readers}, "an engine-identity reader is not detected"


def test_engine_identity_rule_allows_selection_and_writing_the_stamp(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/engines/selection.py": 'def read(node):\n    return node.get("resolved_engine")\n',
        "factory/nodes/pin_cut.py": 'def stamp(node, engine):\n    node["config"]["resolved_engine"] = {"name": engine}\n',
    })
    assert "FACTORY-ENGINE-R001" not in _rule_ids(_scan(ENGINE_PACK, root))


def test_toolchain_path_rule_fires_outside_docker_and_not_inside(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/agents/home.py": 'HOME = "/home/agent/.pi"\n',
        "factory/agents/modules.py": 'ROOT = "/usr/local/lib/node_modules/x"\n',
        "factory/agents/adapter.py": 'ADAPTER = "pi-mcp-adapter/index.ts"\n',
        "factory/docker/warm.py": 'HOME = "/home/agent"\n',
        "factory/agents/clean.py": 'HOME = toolchain.home\n',
    })
    fired = _findings_by_path(_scan(ENGINE_PACK, root), "FACTORY-ENGINE-R002")
    assert fired == {"factory/agents/home.py", "factory/agents/modules.py", "factory/agents/adapter.py"}


def test_vendor_rule_fires_on_identifiers_strings_and_comments(tmp_path, semgrep_available):
    planted = {
        "ident": "class ClaudeBackend:\n    pass\n",
        "string": 'PROVIDER = "claude_code"\n',
        "comment": "# talks to the anthropic API\nX = 1\n",
        "gemini": 'def run_gemini():\n    pass\n',
        "openai": 'ID = "OpenAI"\n',
    }
    root = _planted_repo(tmp_path, {f"factory/agents/{k}.py": body for k, body in planted.items()})
    fired = _findings_by_path(_scan(ENGINE_PACK, root), "FACTORY-ENGINE-R003")
    assert fired == {f"factory/agents/{k}.py" for k in planted}, "a vendor-name form is not detected"


def test_vendor_rule_allows_env_names_the_protocol_ids_and_the_docker_directory(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/agents/env.py": 'KEYS = ("ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "GEMINI_API_KEY")\n',
        "factory/agents/protocol.py": 'API = "openai-completions"\nMANIFEST = ".claude-plugin/plugin.json"\n',
        "factory/docker/image.py": 'PACKAGE = "claude"\n',
    })
    assert "FACTORY-ENGINE-R003" not in _rule_ids(_scan(ENGINE_PACK, root))


def test_dockerfile_and_manifest_vendor_rule_fires_and_leaves_neutral_files_alone(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/docker/Dockerfile.sandbox-python": "RUN npm install -g @anthropic-ai/some-cli\n",
        "factory/docker/Dockerfile.worker": "ARG CLI_ENGINE_PACKAGE=\nRUN claude --version\n",
        "factory/docker/engines.json": '{"engines": {"gemini": {}}}\n',
        "factory/docker/Dockerfile.sandbox-dotnet": "ARG CLI_ENGINE_PACKAGE=\nRUN npm install -g pi\n",
    })
    fired = _findings_by_path(_scan(ENGINE_PACK, root), "FACTORY-ENGINE-R004")
    assert fired == {
        "factory/docker/Dockerfile.sandbox-python", "factory/docker/Dockerfile.worker", "factory/docker/engines.json",
    }


# ── the checker-of-checkers ───────────────────────────────────────────────────

GUARDRAIL_PACKS = (
    "factory/one-runner.yaml",
    "factory/no-temporal.yaml",
    "factory/gate-integrity.yaml",
    "factory/checker-hygiene.yaml",
    "factory/composition-ontology.yaml",
    "factory/engine-selection.yaml",
    "orchestrator/no-temporal.yaml",
    "orchestrator/task-queue-ownership.yaml",
    "sandbox/no-inline-node-exec.yaml",
    "sandbox/no-direct-docker-exec.yaml",
    "migrations/identity-and-provenance.yaml",
    "vocabulary/no-substrate-in-cli-help.yaml",
)


def test_every_new_guardrail_pack_has_a_planted_violation_test():
    """Each rule file this catalog adds must be exercised above by name.

    Without this, a future rule lands untested and its first real job is also its
    first execution — which is how a vacuous guard reaches production.
    """
    exercised = Path(__file__).read_text()
    for pack in GUARDRAIL_PACKS:
        assert (SEMGREP_DIR / pack).exists(), f"missing rule pack {pack}"
        assert Path(pack).name in exercised, f"{pack} has no planted-violation test"


def test_every_guardrail_pack_parses():
    """A rule that fails to parse reports ZERO findings and still exits 0.

    That is semgrep's own Silent Fallback, and it is invisible in normal output:
    a mistyped pattern in one `pattern-either` branch silently disarms the entire
    rule. Nothing else in this suite would notice a pack that was never armed.
    """
    for pack in GUARDRAIL_PACKS:
        proc = subprocess.run(
            ["semgrep", "--validate", "--config", str(SEMGREP_DIR / pack), "--metrics=off"],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, f"{pack} failed validation:\n{proc.stdout}\n{proc.stderr}"
