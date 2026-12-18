"""Export a fresh synthetic integration exchange with non-expired deadlines."""

import json
from copy import deepcopy
from pathlib import Path

from .contracts import Decision, Event, Incoming
from .demo import Fixture
from .dialogue import read_specs
from .planning import Proposal
from .tools import schema


def write(name, data):
    out = Path("examples")
    out.mkdir(exist_ok=True)
    (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    f = Fixture()
    e = f.event()
    write("event.json", e.model_dump(mode="json"))
    write("event.schema.json", Event.model_json_schema())
    write("incoming.schema.json", Incoming.model_json_schema())
    write("proposal.schema.json", Proposal.model_json_schema())
    write("decision.schema.json", Decision.model_json_schema())
    write(
        "read-tools.json",
        {
            name: {"description": desc, "parameters": params}
            for name, (desc, params) in read_specs(schema()).items()
        },
    )
    write("central-reads.json", f.data)
    original = f.advise

    def export(event, data):
        proposal = original(event, data)
        if not data["resources"]["resources"]["pump_available"]:
            write("member3-request.json", data)
            write("member3-response.json", dict(success=True, data=proposal, error=None))
        return proposal

    f.advise = export
    f.agent.process(e)
    f.data["plan"]["version"] = 3
    prompt = f.chat("मेरा पानी का पंप खराब हो गया है")
    confirm = f.inbound(prompt=prompt)
    inbound = f.db.context(confirm)[0]
    inbound.pop("seq")
    before = deepcopy(f.data["plan"])
    reply = f.agent.process(confirm)
    write(
        "confirmation.json",
        dict(prompt=prompt, response=inbound, queue=confirm.model_dump(mode="json"), reply=reply),
    )
    write(
        "central-writes.json",
        dict(
            previous_plan=before,
            writes=[
                dict(operation_id=key, body=body, result=result)
                for key, (body, result) in list(f.ops.items())[2:]
            ],
        ),
    )
    # Capture a production-shaped multi-plot request without changing the v1 examples.
    f = Fixture(lang="en")
    f.data["risk"]["plot_assessments"][0]["risk_level"] = "CRITICAL"
    f.data["risk"]["change_codes"] = ["EARLIER_ONSET", "TEMPERATURE_DROP"]
    f.data["farm"]["plots"][0]["growth_stage"] = "Seedling"
    original = f.advise

    def combined(event, data):
        proposal = original(event, data)
        write("combined-request.json", data)
        write(
            "combined-response.json", dict(success=True, data={"options": [proposal]}, error=None)
        )
        return proposal

    f.advise = combined
    prompt = f.chat(
        "water 2000, budget 500, electricity 2 hours, 1 worker absent, tractor broken, time 45 min"
    )
    reply = f.chat(prompt=prompt)
    write("combined-turn.json", dict(prompt=prompt, reply=reply))


if __name__ == "__main__":
    main()
