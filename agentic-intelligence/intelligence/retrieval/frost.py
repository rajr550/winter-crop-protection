"""Source-linked review drafts only. No task or publication interface."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..ingestion.frost import RELEASE, ROWS, SOURCES
from .releases import vector


class Scenario(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        str_to_lower=True,
        str_strip_whitespace=True,
    )
    crop: Literal["tomato", "potato", "wheat", "mustard", "grapes"]
    stage: str = Field(min_length=1, max_length=60)
    cultivar: str = Field(default="", max_length=60)
    phase: Literal["before", "after", "seasonal"] = "before"
    frost_warning: bool = False
    minimum_c: float | None = Field(default=None, ge=-70, le=60)
    resources: list[str] = Field(default_factory=list, max_length=20)
    question: str = Field(default="frost protection and damage", max_length=300)
    wind_ms: float | None = Field(default=None, ge=0)
    rotation_s: int | None = Field(default=None, gt=0)
    area_ha: float | None = Field(default=None, gt=0, le=100000)
    run_hours: float | None = Field(default=None, gt=0, le=72)
    water_l: float | None = Field(default=None, ge=0)
    flow_l_min: float | None = Field(default=None, ge=0)


def design(row, s, item):
    rate = next(
        (
            d["mm_hour"]
            for d in row["design"]
            if d["minimum_c"] == s.minimum_c
            and d["rotation_s"] == s.rotation_s
            and s.wind_ms is not None
            and s.wind_ms <= d["wind_max_ms"]
        ),
        None,
    )
    if not rate or None in (s.area_ha, s.run_hours, s.water_l, s.flow_l_min):
        return "No exact design row or incomplete supply data. No interpolation."
    # One mm over one hectare is 10,000 L. Duration is a user assumption.
    litres_hour = rate * 10000 * s.area_ha
    item["capacity"] = dict(
        mm_hour=rate, litres_hour=litres_hour, litres_for_assumed_window=litres_hour * s.run_hours
    )
    if s.flow_l_min * 60 < litres_hour or s.water_l < litres_hour * s.run_hours:
        return "Insufficient flow or total water for assumed duration."


def screen(row, s, item):
    if row["phase"] != s.phase:
        return "Outside requested time window."
    if s.phase == "before" and not s.frost_warning:
        return "No confirmed frost warning."
    if s.phase == "after" and (s.minimum_c is None or s.minimum_c >= 0):
        return "No recorded subfreezing exposure."
    missing = set(row["resources"]) - set(s.resources)
    if "water" in row["resources"] and s.water_l == 0:
        missing.add("water")
    if missing:
        return "Missing or unconfirmed: " + ", ".join(sorted(missing))
    if "design" in row:
        return design(row, s, item)
    if row["source"] == "nc" and (s.minimum_c is None or s.minimum_c < (31 - 32) * 5 / 9):
        return "Unknown minimum or colder than cited frost band. Cover performance unverified."


def review(db, encoder, s: Scenario):
    # Crop and stage are hard SQL filters. Materials constrain feasibility, not intent.
    query = s.question or "frost protection"
    results = db.execute(
        """SELECT evidence FROM frost_review
        WHERE release=%s AND model=%s AND crop=%s AND %s=ANY(stages)
        ORDER BY embedding <=> %s::vector, id""",
        (
            RELEASE,
            encoder.embedding,
            s.crop,
            s.stage,
            vector(encoder.embed(query), encoder.dimensions),
        ),
    ).fetchall()
    expected = {r["id"]: r for r in ROWS if r["crop"] == s.crop and s.stage in r["stages"]}
    if len(results) != len(expected) or any(expected.pop(r["id"], None) != r for (r,) in results):
        raise ValueError("Evidence index incomplete or changed. Rebuild before use.")
    report = dict(
        release=RELEASE,
        status="expert_review_required",
        publishable=False,
        scenario=s.model_dump(),
        options=[],
        references=[],
        withheld=[],
        sources={},
        review=[
            "Confirm local district, cultivar, forecast and stage.",
            "Validate quantities, labour time, cost and translations before field use.",
        ],
    )
    for (row,) in results:
        item = row.copy()
        for key in [row["source"], *row.get("context", [])]:
            report["sources"][key] = {k: v for k, v in SOURCES[key].items() if k != "anchors"}
        if row.get("cultivar", s.cultivar) != s.cultivar:
            report["withheld"].append(
                {
                    "id": row["id"],
                    "reason": "Cultivar mismatch or unknown.",
                    "source": row["source"],
                }
            )
            continue
        if row["phase"] in ("reference", "historical"):
            if "temperature" in row:
                temp = row["temperature"]
                item["reference_c"] = [
                    round((x - 32) * 5 / 9, 2) if temp["unit"] == "F" else x for x in temp["values"]
                ]
            report["references"].append(item)
            continue
        reason = screen(row, s, item)
        if reason:
            report["withheld"].append(
                {
                    "id": row["id"],
                    "source": row["source"],
                    "reason": reason,
                    **({"capacity": item["capacity"]} if "capacity" in item else {}),
                }
            )
        else:
            report["options"].append(item)
    if not report["options"]:
        report["review"].append("No supported option for these conditions. Seek local assessment.")
    return report
