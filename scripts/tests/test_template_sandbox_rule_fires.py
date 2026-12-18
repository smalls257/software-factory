"""FACTORY-TEMPLATE-R001 must fire on bare Jinja2 environments (F-13) and spare the sandboxed module."""

from __future__ import annotations

from scripts.tests.test_guardrail_rules_fire import SEMGREP_DIR, _findings_by_path, _planted_repo, _scan

PACK = SEMGREP_DIR / "factory" / "template-sandbox.yaml"


def test_bare_jinja_environment_and_template_are_banned_outside_the_sandbox_module(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "factory/nodes/env.py": "import jinja2\nE = jinja2.Environment()\n",
        "factory/nodes/tpl.py": "from jinja2 import Template\nT = Template('x')\n",
        "factory/nodes/ok.py": "from jinja2.sandbox import SandboxedEnvironment\nE = SandboxedEnvironment()\n",
        "factory/agents/prompt_templates.py": "from jinja2.sandbox import SandboxedEnvironment\nE = SandboxedEnvironment()\n",
    })
    fired = _findings_by_path(_scan(PACK, root), "FACTORY-TEMPLATE-R001")
    assert fired == {"factory/nodes/env.py", "factory/nodes/tpl.py"}
