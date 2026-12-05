"""Load the pure-Python modules without importing Home Assistant."""

import importlib.util
import pathlib
import sys

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "ladbrador"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"ladbrador_{name}", PKG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


planner = _load("planner")
regulator = _load("regulator")
meter = _load("meter")
capacity = _load("capacity")
