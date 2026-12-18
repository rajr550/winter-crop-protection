"""Validate the whole file before making any rule available."""
from pathlib import Path
from pydantic import TypeAdapter
from ..validation.models import Rule

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT.parent / "shared"


def load(simulation=False):
    path = (SHARED / "mock_data" / "simulation-rules.json" if simulation
            else ROOT / "knowledge_base" / "rules.json")
    rules = TypeAdapter(list[Rule]).validate_json(path.read_bytes())
    if len({r.code for r in rules}) != len(rules):
        raise ValueError("duplicate rule code")
    expected = "simulation" if simulation else "approved"
    if not simulation and any(r.decision == "simulation" for r in rules):
        raise ValueError("simulation data in operational file")
    return tuple(r for r in rules if r.decision == expected)


if __name__ == "__main__":
    print("Approved operations:", len(load()))
    print("Isolated test rules:", len(load(True)))
