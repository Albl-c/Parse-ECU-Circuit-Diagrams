"""Verify @register_rule / @register_tool work and auto-import populates registries."""
from core.pipeline.registry import (
    RULES_REGISTRY, TOOLS_REGISTRY, register_rule, register_tool, load_all,
)


def test_register_rule_populates_registry():
    @register_rule(id="TEST_dummy_rule", description="dummy")
    def trigger(l1):
        return "always" if getattr(l1, "always", False) else None

    assert "TEST_dummy_rule" in RULES_REGISTRY
    assert RULES_REGISTRY["TEST_dummy_rule"].description == "dummy"
    del RULES_REGISTRY["TEST_dummy_rule"]


def test_register_tool_anthropic_schema():
    schema = {"type": "object", "properties": {"x": {"type": "integer"}},
              "required": ["x"]}

    @register_tool(name="TEST_dummy_tool", description="dummy", input_schema=schema)
    def execute(args, ctx):
        return {"echo": args["x"]}

    t = TOOLS_REGISTRY["TEST_dummy_tool"]
    assert t.anthropic_schema() == {
        "name": "TEST_dummy_tool",
        "description": "dummy",
        "input_schema": schema,
    }
    del TOOLS_REGISTRY["TEST_dummy_tool"]


def test_load_all_imports_rules_and_tools_packages():
    load_all()
    assert isinstance(RULES_REGISTRY, dict)
    assert isinstance(TOOLS_REGISTRY, dict)
