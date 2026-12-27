# The proxy cars.
import json
import os

with open(os.path.join(os.path.dirname(__file__), "data", "proxies.json"), encoding="utf-8") as fh:
    ALL = json.load(fh)
BY_ID = {c["id"]: c for c in ALL}
BY_NAME = {c["name"]: c for c in ALL}


def missing(car, bases):
    """The bases that the proxy does not have, of a list of base materials."""
    return sorted({b for b in bases if any(b == m or (m.endswith("_") and b.startswith(m)) for m in car["missing"])})
