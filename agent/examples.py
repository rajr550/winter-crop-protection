"""Export a fresh synthetic integration exchange with non-expired deadlines."""

import json
from copy import deepcopy
from pathlib import Path

from .contracts import Event, Incoming
from .demo import Fixture
from .planning import Proposal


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


if __name__ == "__main__":
    main()
