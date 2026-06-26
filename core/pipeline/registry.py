"""Pluggable rule + tool registry.

Usage:
    @register_rule(id="R1_bfs_dead", description="...")
    def trigger(l1: L1Result) -> Optional[str]: ...

    @register_tool(name="recrop", description="...", input_schema={...})
    def execute(args: dict, ctx: Context) -> dict: ...
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional


@dataclass
class Rule:
    id: str
    description: str
    trigger: Callable[[Any], Optional[str]]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    execute: Callable[[dict, Any], dict]

    def anthropic_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


RULES_REGISTRY: dict[str, Rule] = {}
TOOLS_REGISTRY: dict[str, Tool] = {}


def register_rule(*, id: str, description: str):
    def deco(func):
        if id in RULES_REGISTRY:
            raise ValueError(f"duplicate rule id: {id}")
        RULES_REGISTRY[id] = Rule(id=id, description=description, trigger=func)
        return func
    return deco


def register_tool(*, name: str, description: str, input_schema: dict):
    def deco(func):
        if name in TOOLS_REGISTRY:
            raise ValueError(f"duplicate tool name: {name}")
        TOOLS_REGISTRY[name] = Tool(
            name=name, description=description,
            input_schema=input_schema, execute=func,
        )
        return func
    return deco


def load_all() -> None:
    """Import rules + tools packages so all decorators fire."""
    import importlib
    importlib.import_module("core.pipeline.rules")
    importlib.import_module("core.pipeline.tools")
