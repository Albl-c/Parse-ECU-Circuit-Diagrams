"""Verdict post-processing decorators.

A decorator gets the final Verdict (after L1/L3) plus task/L1 context
and may return a modified Verdict before L4 persistence.

Usage:
    @register
    class MyDecorator:
        name = "my_decorator"
        def apply(self, verdict, ctx, task, l1): ...
"""
from __future__ import annotations

from typing import Protocol

from core.pipeline.types import (
    Context, L1Result, PinTask, Verdict,
)


class Decorator(Protocol):
    name: str

    def apply(self, verdict: Verdict, ctx: Context,
              task: PinTask, l1: L1Result) -> Verdict: ...


_REGISTRY: list[Decorator] = []


def register(decorator):
    """Register either a Decorator instance or a class (instantiated here)."""
    if isinstance(decorator, type):
        decorator = decorator()
    _REGISTRY.append(decorator)
    return decorator


def all_decorators() -> list[Decorator]:
    return list(_REGISTRY)


def apply_all_decorators(verdict: Verdict, ctx: Context,
                         task: PinTask, l1: L1Result) -> Verdict:
    for d in _REGISTRY:
        verdict = d.apply(verdict, ctx, task, l1)
    return verdict


def load_all() -> None:
    """Import all decorator modules so their @register fires."""
    import importlib
    import pkgutil

    for mod in pkgutil.iter_modules(__path__):
        if mod.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{mod.name}")
