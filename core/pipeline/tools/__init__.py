"""Auto-import all tool modules so @register_tool decorators fire."""
import importlib
import pkgutil

for _mod in pkgutil.iter_modules(__path__):
    if _mod.name == "__init__":
        continue
    importlib.import_module(f"{__name__}.{_mod.name}")
