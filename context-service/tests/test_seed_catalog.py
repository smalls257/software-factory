from src.seed_catalog import SEED_STATE_FIELDS, SEED_TOOLS


def test_output_tools_have_input_schema():
    output_tools = [t for t in SEED_TOOLS if t.get("server") == "output_tools"]
    assert len(output_tools) >= 3, "Expected at least 3 output tools"
    for tool in output_tools:
        assert tool.get("input_schema"), f"Output tool '{tool['name']}' has no input_schema"
        assert "properties" in tool["input_schema"], f"Output tool '{tool['name']}' input_schema has no properties"


def test_every_tool_references_a_server():
    for tool in SEED_TOOLS:
        assert tool.get("server"), f"Tool '{tool['name']}' has no server reference"


def test_seed_state_fields_exclude_retired_intake_fields():
    names = {f["name"] for f in SEED_STATE_FIELDS}
    assert not names & {
        "idea_text", "product_brief", "epic_id", "tech_brief", "tech_briefs",
        "task_ids", "jira_keys", "advanced_at", "project_id", "conversation_id",
    }


def test_seed_state_fields_include_check_contract_fields():
    names = {f["name"] for f in SEED_STATE_FIELDS}
    assert {"stack", "check_outcome", "check_report", "rework_count", "rework_target"} <= names


def test_seed_state_fields_have_unique_names_and_descriptions():
    names = [f["name"] for f in SEED_STATE_FIELDS]
    assert len(names) == len(set(names))
    assert all(f["description"] for f in SEED_STATE_FIELDS)
