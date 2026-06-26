"""Auto-import all rule modules so @register_rule decorators fire."""
import importlib
import pkgutil

for _mod in pkgutil.iter_modules(__path__):
    if _mod.name.startswith("r"):
        importlib.import_module(f"{__name__}.{_mod.name}")
