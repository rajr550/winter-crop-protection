"""Isolated checkpoint for the v1.0 pump-failure example."""

from datetime import timedelta

from . import domain as d
from . import plans
from .database import query
from .demo import seed, token, uid
from .mutations import Proposal
from .simulation import START


def worker(key, operation):
    return token(
        key, "worker", farmer=str(uid(101)), incident=str(uid(106)), operation=operation
    )


def prompt(now):
    return dict(
        delivery_id=str(uid(114)),
        farmer_id=str(uid(101)),
        frame=dict(
            type="CONFIRMATION_REQUEST",
            message_id=str(uid(115)),
            seq=1,
            conversation_id=str(uid(107)),
            confirmation_id=str(uid(113)),
            content="क्या पंप को अनुपलब्ध दर्ज करें?",
            change={"pump_available": False},
            resource_version=5,
            expires_at=(now + timedelta(minutes=15)).isoformat(),
        ),
    )


def answer(accept=True):
    return dict(
        type="CONFIRMATION_RESPONSE",
        message_id=str(uid(116)),
        conversation_id=str(uid(107)),
        incident_id=str(uid(106)),
        confirmation_id=str(uid(113)),
        accepted=accept,
    )


def proposal():
    data = d.fixture("replacement")
    data["expected_version"] = data.pop("version") - 1
    return data


def setup(c):
    seed(c)
    query(
        c,
        "UPDATE farm_resources SET version=5,resources=:r WHERE farm_id=:f",
        r=d.fixture("resources")["resources"],
        f=uid(102),
    )
    data = proposal()
    data["resource_version"] = 5
    data["estimated_cost_inr"] = 50
    pump = plans.CATALOG[str(uid(118))]
    data["tasks"].append(
        dict(
            data["tasks"][0],
            task_id=str(uid(118)),
            priority=2,
            action=pump["action"],
            required_resources=pump["resources"],
            reason="Simulation",
        )
    )
    for version in range(3):
        data["expected_version"] = version
        data["tasks"][0]["reason"] = f"Simulation checkpoint {version + 1}"
        plans.publish(c, uid(101), uid(106), Proposal.model_validate(data), START)
    # Historical fixture versions precede the connected clients.
    query(c, "UPDATE outbox_events SET state='RECORDED' WHERE destination='SOCKET'")
