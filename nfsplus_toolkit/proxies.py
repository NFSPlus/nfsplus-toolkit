# The proxy cars and their materials.
import json
import os

DATA = os.path.join(os.path.dirname(__file__), "data")
with open(os.path.join(DATA, "proxies.json"), encoding="utf-8") as fh:
    ALL = json.load(fh)
with open(os.path.join(DATA, "materials.json"), encoding="utf-8") as fh:
    MATERIALS = json.load(fh)
BY_ID = {c["id"]: c for c in ALL}
BY_NAME = {c["name"]: c for c in ALL}


def materials_of(car):
    """The names of the materials of the car in the game."""
    return [MATERIALS["names"][i] for i in MATERIALS["cars"].get(car["id"], ())]


def missing(car, bases):
    """The bases that the proxy does not have, of a list of base materials."""
    return sorted({b for b in bases if any(b == m or (m.endswith("_") and b.startswith(m)) for m in car["missing"])})
