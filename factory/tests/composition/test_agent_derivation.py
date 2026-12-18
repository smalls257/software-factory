"""Derivation of one Agent definition from the three representations it absorbs.

The precedence encoded here is not a preference — it is a transcription of what
factory/nodes/_shared.py:254-260 already does at runtime, where the merge order
{**provider_env, **agent_env_overrides(role), **catalog_env_overrides(state)}
makes the catalog the last writer and therefore the winner. Encoding any other
order here would be a capability delta wearing a tidy-up's clothes.
"""
from factory.result import Ok
import pytest

from factory.composition.agent_derivation import canonical_json, derive_agent_definition


def _recipe():
    return {
        "description": "Writes the implementation.",
        "instructions": "You are a coder.",
        "prompt": "Implement {{ task }}.",
        "parameters": [{"key": "task", "input_type": "string", "requirement": "required"}],
    }


def _role_config():
    return {
        "recipe": "coder",
        "submit_tool": "submit_coder_report",
        "output_file": "report.json",
        "pi_tools": ["read", "write"],
        "pi_extension": "/opt/pi/coder.js",
        "unix_user": "agent-factory",
        "readonly": ["/opt/factory_pkg"],
        "max_retries": 2,
    }


def _catalog_node():
    return {
        "name": "coder",
        "defaults": {"model": "catalog-model", "provider_id": "local-llama"},
        "tool_assignments": [{"tool_ref": "submit_coder_report", "permissions": {}}],
    }


def _agent_profile():
    return {
        "role": "coder",
        "model": "profile-model",
        "provider_id": "other-provider",
        "max_tokens": 16384,
        "allowed_mcp_servers": ["should-not-appear"],
    }


class TestModelBinding:
    def test_catalog_wins_over_agent_profile(self):
        """build_role_env applies catalog_env_overrides last, so catalog is the
        live winner. The derivation must reproduce that, not improve on it."""
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert definition["model_binding"]["model"] == "catalog-model"
        assert definition["model_binding"]["provider_id"] == "local-llama"

    def test_agent_profile_supplies_the_binding_when_the_catalog_declares_none(self):
        catalog = _catalog_node()
        catalog["defaults"] = {}

        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), catalog, _agent_profile())

        assert definition["model_binding"]["model"] == "profile-model"
        assert definition["model_binding"]["provider_id"] == "other-provider"

    def test_max_tokens_rides_the_binding_from_the_profile_only(self):
        """The catalog's copy of this field was dropped as never-read in
        019_drop_timeout_max_tokens.sql; the profile's copy is the operator-set
        one, so the derivation must take it from there and nowhere else."""
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert definition["model_binding"]["max_tokens"] == 16384

    def test_no_source_yields_none_not_an_empty_binding(self):
        """None means 'nothing declared it'; {} would mean 'declared, empty'. A
        role with no binding must be findable, not silently defaulted — the
        runtime's require_model_config raises on a missing PI_MODEL, and the
        derivation must not paper over the same gap."""
        definition = derive_agent_definition("coder", _recipe(), _role_config(), None, None)

        assert definition["model_binding"] is None


class TestPrompt:
    def test_prompt_comes_from_the_recipe_not_the_catalog(self):
        """The recipe file is the live winner for every seeded agent node: they
        all carry function_ref, so _run_generic_agent — the only reader of
        catalog defaults.system_prompt — never executes for them."""
        catalog = _catalog_node()
        catalog["defaults"]["system_prompt"] = "STALE CATALOG COPY"
        catalog["defaults"]["task_prompt_template"] = "STALE CATALOG TASK"

        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), catalog, _agent_profile())

        assert definition["prompt"]["system"] == "You are a coder."
        assert definition["prompt"]["task_template"] == "Implement {{ task }}."

    def test_a_recipe_without_a_task_template_yields_none_for_that_half(self):
        """5 of 9 recipes have no `prompt` key — their task text arrives as a
        runtime message. Inventing an empty string would make 'has no template'
        indistinguishable from 'has an empty one'."""
        recipe = _recipe()
        del recipe["prompt"]

        definition = derive_agent_definition(
            "coder", recipe, _role_config(), _catalog_node(), _agent_profile())

        assert definition["prompt"]["system"] == "You are a coder."
        assert definition["prompt"]["task_template"] is None


class TestExecutionEnvironment:
    def test_isolation_fields_are_carried_not_dropped(self):
        """Amendment 3. unix_user drives FACTORY_ISOLATION=unix_user; dropping it
        would leave the definition unable to express a role that runs today."""
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        env = definition["execution_environment"]
        assert env["unix_user"] == "agent-factory"
        assert env["readonly"] == ["/opt/factory_pkg"]
        assert env["max_retries"] == 2


class TestSkills:
    def test_an_empty_pi_tools_list_stays_declared_not_none(self):
        """A role that declares pi_tools: [] said "no tools, deliberately" —
        collapsing that into None would make it indistinguishable from a role
        whose role_config never mentions pi_tools at all."""
        role_config = _role_config()
        role_config["pi_tools"] = []

        definition = derive_agent_definition(
            "coder", _recipe(), role_config, _catalog_node(), _agent_profile())

        assert definition["skills"] is not None
        assert definition["skills"]["pi_tools"] == []
        assert definition["skills"]["pi_extension"] == "/opt/pi/coder.js"

    def test_no_skill_fields_declared_yields_none(self):
        role_config = _role_config()
        del role_config["pi_tools"]
        del role_config["pi_extension"]

        definition = derive_agent_definition(
            "coder", _recipe(), role_config, _catalog_node(), _agent_profile())

        assert definition["skills"] is None


class TestOutputContract:
    def test_submit_tool_and_output_file_are_the_contract(self):
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert definition["output_contract"]["submit_tool"] == "submit_coder_report"
        assert definition["output_contract"]["output_file"] == "report.json"

    def test_an_empty_output_file_stays_declared_not_none(self):
        """"" means the role_config explicitly set output_file to empty, not
        that it never mentioned it — those two must stay distinguishable, the
        same rule the migration, model and repository already hold to."""
        role_config = _role_config()
        role_config["output_file"] = ""

        definition = derive_agent_definition(
            "coder", _recipe(), role_config, _catalog_node(), _agent_profile())

        assert definition["output_contract"] is not None
        assert definition["output_contract"]["output_file"] == ""
        assert definition["output_contract"]["submit_tool"] == "submit_coder_report"


class TestDeadFieldsAreNotCarriedForward:
    def test_catalog_defaults_tools_and_permissions_are_dropped(self):
        """Confirmed dead: seed_catalog.py never populates them and nothing reads
        them. Carrying a dead field into the new registry would make the registry
        inherit the sprawl it exists to end."""
        catalog = _catalog_node()
        catalog["defaults"]["tools"] = ["should-not-appear"]
        catalog["defaults"]["permissions"] = {"should": "not-appear"}

        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), catalog, _agent_profile())

        assert "should-not-appear" not in str(definition["skills"])
        assert "not-appear" not in str(definition["skills"])

    def test_catalog_tool_assignments_are_dropped(self):
        """Traced end to end and dead on both sides: DB → catalog_repository
        → resolved-node JSON → HttpCatalogResolver.MapTools → NodeConfig.Tools,
        which no C# code ever dereferences, and zero hits in factory/. The only
        other reader is tool_repository's reverse `used_by` lookup for an admin
        API — introspection, not execution."""
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert "tool_assignments" not in (definition["skills"] or {})

    def test_profile_allowed_mcp_servers_is_dropped(self):
        """Deserialized into AgentRoleConfig and never read. The comment above
        TerminalSessionFactory.cs:286 says roles needing tools 'should have
        AllowedMcpServers configured', directly above logic that checks
        `role is "intake"` and nothing else."""
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert "should-not-appear" not in str(definition)

    def test_recipe_version_and_title_are_dropped(self):
        recipe = _recipe()
        recipe["version"] = "1.0.0"
        recipe["title"] = "Coder"

        definition = derive_agent_definition(
            "coder", recipe, _role_config(), _catalog_node(), _agent_profile())

        assert "1.0.0" not in str(definition)


class TestDeterministicSerialization:
    """A definition must serialize to the same bytes every time.

    Slice 4 content-addresses a Pin so that re-running the same version yields
    the same content_hash. That guarantee breaks silently if key order, or an
    absent-versus-null distinction, varies between two derivations of identical
    input — the hash differs, replay is no longer identity, and nothing goes red.
    Pin the canonical form here, while the shape is still cheap to change.
    """

    def test_same_input_yields_identical_bytes(self):
        first = canonical_json(derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile()))
        second = canonical_json(derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile()))

        assert first == second

    def test_key_order_in_the_source_does_not_change_the_bytes(self):
        """Recipes are YAML written by hand. Reordering two keys in a file must
        not change the identity of the agent that file describes."""
        recipe = _recipe()
        reordered = {k: recipe[k] for k in reversed(list(recipe))}

        assert canonical_json(derive_agent_definition(
            "coder", recipe, _role_config(), _catalog_node(), _agent_profile())
        ) == canonical_json(derive_agent_definition(
            "coder", reordered, _role_config(), _catalog_node(), _agent_profile()))

    def test_a_declared_concept_and_an_undeclared_one_do_not_share_an_identity(self):
        """None means 'no source declared this'. A definition missing its model
        binding must not hash the same as one that has it — that is the whole
        job of a content hash, and it is the assertion that fails first if some
        later change starts defaulting None to {}."""
        without = derive_agent_definition("coder", _recipe(), _role_config(), None, None)
        with_binding = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert without["model_binding"] is None
        assert canonical_json(without) != canonical_json(with_binding)

    def test_provenance_does_not_change_the_identity(self):
        """derived_from records which older representation a row was copied out
        of. Two definitions describing the same agent must share an identity even
        if one was imported and the other hand-authored — otherwise the legacy
        import hands every agent a second, unequal identity for no behavioural
        reason."""
        imported = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())
        hand_authored = {**imported, "derived_from": None}

        assert canonical_json(imported) == canonical_json(hand_authored)

    def test_serialization_carries_no_wall_clock_value(self):
        """created_at/updated_at are database facts, not definition content. A
        timestamp inside the hashed form would make every re-derivation a new
        identity, which defeats the entire point of content-addressing."""
        blob = canonical_json(derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile()))

        assert "created_at" not in blob
        assert "updated_at" not in blob


class TestProvenance:
    def test_derived_from_records_every_source_present(self):
        definition = derive_agent_definition(
            "coder", _recipe(), _role_config(), _catalog_node(), _agent_profile())

        assert definition["derived_from"] == {
            "recipe": "coder",
            "role_config": "coder",
            "catalog_node": "coder",
            "agent_profile": "coder",
        }

    def test_derived_from_omits_sources_that_did_not_exist(self):
        definition = derive_agent_definition("coder", _recipe(), _role_config(), None, None)

        assert definition["derived_from"] == {"recipe": "coder", "role_config": "coder"}


class TestParityWithTodaysLiveResolution:
    """The zero-capability-delta claim, made falsifiable.

    Every assertion here compares the derived definition against the value the
    CURRENT code path produces for the same role. If a derivation choice quietly
    improved on today's behaviour, these fail. That is the point: slice 2 is a
    consolidation, and a consolidation that changes an outcome has overshot.
    """

    @pytest.mark.parametrize("role_name,params", [
        ("pull_request_risk_scorer", {"pr_title": "fix: x", "pr_body": "y"}),
    ])
    def test_derived_prompt_matches_the_live_rendered_recipe_when_a_task_template_is_declared(
        self, role_name, params
    ):
        """These four roles all carry a `prompt` key, so the derivation stores a
        real (unrendered) task template alongside the system template. Parity
        cannot mean comparing that raw template to itself — it means: render
        what the registry stored, the same way the live consumer renders it
        (pi.py:_render_recipe, which calls Jinja2's Template.render), and
        compare the two rendered outputs. Comparing unrendered strings would
        pass even if the registry's stored template and the live recipe file
        had silently diverged in template syntax the render step would expose.
        """
        import yaml
        from pathlib import Path
        from jinja2 import Template
        from factory.role_runner import _load_role_config
        from factory.agents.backends.pi import _render_recipe

        role_config = _load_role_config(role_name)
        # role yaml's `recipe:` field already carries the .yaml suffix (see
        # factory/roles/pull_request_risk_scorer.yaml: "recipe: pull_request_risk_scorer.yaml") — stem() strips it
        # so appending ".yaml" below doesn't double it.
        recipe_name = Path(role_config.get("recipe", role_name)).stem
        # test file lives at factory/tests/composition/, so parents[2] is the
        # factory/ package root — relative "factory/recipes" broke under any
        # cwd other than the repo root.
        factory_root = Path(__file__).parents[2]
        recipe_path = factory_root / "recipes" / f"{recipe_name}.yaml"
        recipe = yaml.safe_load(recipe_path.read_text())
        assert "prompt" in recipe  # fixture sanity: this role must exercise the declared case

        definition = derive_agent_definition(role_name, recipe, role_config, None, None)
        assert definition["prompt"]["task_template"] is not None

        registry_system_rendered = Template(definition["prompt"]["system"]).render(**params)
        registry_task_rendered = Template(definition["prompt"]["task_template"]).render(**params)

        live_system, live_task = _render_recipe(f"{recipe_name}.yaml", params)

        assert registry_system_rendered == live_system
        assert registry_task_rendered == live_task

    @pytest.mark.parametrize("recipe_stem,params", [
        ("qa-functional", {"project_context": "{}"}),
        ("helper", {"project_context": "{}"}),
        ("end-user-casual", {"project_context": "{}"}),
    ])
    def test_derived_prompt_none_renders_as_the_live_recipes_empty_task_when_undeclared(
        self, recipe_stem, params
    ):
        """qa-functional, helper, and end-user-casual have no `prompt` key: 5 of 9 recipes
        take their task text from a runtime message instead of a template.
        pi.py's live `_render_recipe` collapses that absence to `""` via
        `raw.get("prompt", "")`. The registry instead stores `None`, because
        `None` means 'nothing declared this' everywhere else in this slice and
        `""` would mean 'declared, and empty' — a real distinction the legacy
        render path throws away.

        That divergence is a live incompatibility, not a rounding error: a
        slice-4 consumer that calls `Template(definition["prompt"]["task_template"])`
        directly on a `None` gets a `TypeError`, at exactly the hop the
        registry exists to serve. The contract that closes the gap belongs to
        the consumer, not the registry: rendering a `None` template means
        rendering nothing, i.e. `""`. This test asserts both halves of that
        contract — the registry stores `None`, and treating that `None` as
        `""` reproduces what the live path actually renders — rather than
        skipping the no-prompt roles, which is where the incompatibility lives.
        """
        import yaml
        from pathlib import Path
        from jinja2 import Template
        from factory.agents.backends.pi import _render_recipe

        factory_root = Path(__file__).parents[2]
        recipe_path = factory_root / "recipes" / f"{recipe_stem}.yaml"
        recipe = yaml.safe_load(recipe_path.read_text())
        assert "prompt" not in recipe  # fixture sanity: this role must exercise the undeclared case

        definition = derive_agent_definition(recipe_stem, recipe, {}, None, None)
        assert definition["prompt"]["task_template"] is None

        registry_system_rendered = Template(definition["prompt"]["system"]).render(**params)
        # The consumer's obligation this test documents: None -> "".
        registry_task_rendered = "" if definition["prompt"]["task_template"] is None \
            else Template(definition["prompt"]["task_template"]).render(**params)

        live_system, live_task = _render_recipe(f"{recipe_stem}.yaml", params)

        assert live_task == ""  # confirms the legacy collapse this contract must match
        assert registry_system_rendered == live_system
        assert registry_task_rendered == live_task

    @pytest.mark.parametrize("role_name", ["pull_request_risk_scorer"])
    def test_derived_execution_environment_matches_the_live_role_config(self, role_name):
        from factory.role_runner import _load_role_config

        role_config = _load_role_config(role_name)
        recipe = {"instructions": "irrelevant to this assertion"}

        definition = derive_agent_definition(role_name, recipe, role_config, None, None)
        env = definition["execution_environment"] or {}

        for field in ("unix_user", "readonly", "max_retries"):
            if role_config.get(field) is not None:
                assert env[field] == role_config[field], f"{role_name}.{field} lost in derivation"

    def test_derived_model_binding_matches_the_live_merge_winner(self, monkeypatch):
        """Calls resolve_model_binding (factory/nodes/_shared.py, Task 6) — the
        live merge function — rather than reconstructing its precedence as a
        dict literal in this file. A hand-written literal would only ever
        agree with itself; this compares against the real implementation, so
        it fails if either resolve_model_binding's precedence or this
        derivation's changes and they no longer agree.

        agent_env_overrides makes a live httpx call to the context service, so
        it is monkeypatched exactly as factory/tests/nodes/test_resolve_model_binding.py
        (also Task 6) does — that file confirmed the patch target intercepts
        the call without hitting the network.
        """
        from factory.nodes._shared import resolve_model_binding

        class _State(dict):
            """FactoryState is dict-like for these reads; _shared.py probes .get first."""

        monkeypatch.setattr(
            "factory.nodes._shared.agent_env_overrides",
            lambda role: Ok({"PI_MODEL": "M-profile", "PI_PROVIDER": "P-profile"}),
        )
        state = _State(catalog_model="M-catalog", catalog_provider_id="P-catalog")
        live_binding = resolve_model_binding("coder", state, provider_env={})

        catalog = {"name": "coder", "defaults": {"model": "M-catalog", "provider_id": "P-catalog"}}
        profile = {"role": "coder", "model": "M-profile", "provider_id": "P-profile"}
        definition = derive_agent_definition("coder", {"instructions": "x"}, {}, catalog, profile)

        assert definition["model_binding"]["model"] == live_binding.env["PI_MODEL"]
        assert definition["model_binding"]["provider_id"] == live_binding.env["PI_PROVIDER"]
