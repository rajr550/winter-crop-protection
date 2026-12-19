"""Build a static, shareable simulation replay from a verified joint run. No live API calls."""

import argparse
import hashlib
import json
from html import escape
from pathlib import Path

from verify_phase4 import ROOT, CENTRAL, ADVISOR, check_demo, read

STYLE = """
*{box-sizing:border-box}html{scroll-padding-top:1rem}body{margin:0;background:#f6f6ef;color:#173633;font:17px/1.6 system-ui,sans-serif}
main,header div{max-width:980px;margin:auto;padding:26px clamp(18px,5vw,55px)}
header{background:#113f39;color:white;border-bottom:6px solid #cddf78}
small,nav,strong{font-weight:670}header small{color:#e2ee95;letter-spacing:.09em}
h1{font:normal clamp(2.4rem,6vw,4rem)/1.1 Georgia,serif;margin:22px 0}h2{font-size:1.35rem;line-height:1.25;margin:6px 0 12px}
a{color:#125c51;text-underline-offset:4px}nav{display:flex;flex-wrap:wrap;gap:1rem}
article{padding:24px 0 30px;border-bottom:1px solid #cad5ce;display:grid;grid-template-columns:8rem 1fr;gap:14px}
article>div{min-width:0}article small{color:#386b62}article:target{border-bottom-color:#356c62}
blockquote{padding:17px 20px;background:white;border-left:4px solid #487469;white-space:pre-line;margin:16px 0}
summary{cursor:pointer;font-weight:bold;color:#1a665d}code{font-size:.85rem;overflow-wrap:anywhere}
details{background:#e7efdf;padding:12px 18px;border-radius:9px}p{margin:8px 0 14px}
footer{margin-top:30px}aside{display:flex;gap:25px;flex-wrap:wrap;margin:23px 0}
aside b{display:block;font-size:1.6rem;color:#e2ee95}aside span{font-size:.89rem}
@media(max-width:560px){article{display:block}aside{gap:16px}nav{font-size:15px}article small{font-size:14px}}
@media print{article{break-inside:avoid}header,header small,aside b{background:white;color:black}nav{display:none}}
"""


def build(folder, out):
    result = check_demo(folder)
    journal = json.loads(read(folder / "journey.json"))
    examples = journal["examples"]
    messages = examples["messages"]["items"]
    alert, original, preview, confirm, replacement = journal["demo"]
    assert [m["seq"] for m in messages] == list(range(1, 10))
    assert messages[7]["accepted"] and messages[7]["confirmation_id"] == confirm["confirmation_id"]
    assert examples["plan"]["version"] == 4 and examples["dashboard"]["active_plan"]["version"] == 4
    assert alert["incident_id"] == examples["notice"]["incident_id"]
    out.mkdir(parents=True, exist_ok=True)

    def save(name, body):
        (out / name).write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf8")

    save("openapi.json", json.loads(read(folder / "openapi.json")))
    # Export real synthetic frames and responses only. Never export bearer tokens or socket tickets.
    save(
        "examples.json",
        dict(
            simulation=True,
            http={k: dict(success=True, data=v, error=None) for k, v in examples.items()},
            socket=[alert, *messages],
            deep_link="/incidents/" + alert["incident_id"],
            withdrawal=journal["withdrawal"],
        ),
    )
    save(
        "evidence.json",
        {
            k: journal[k]
            for k in (
                "release",
                "manifest",
                "model",
                "embedding",
                "publications",
                "generation_count",
                "retrieval_seconds",
                "model_seconds",
                "outbox_age_seconds",
                "queue_age_seconds",
                "timeline",
                "restored",
                "put_statuses",
                "last_success",
                "stale_age_seconds",
                "consumers",
                "budget_flags",
            )
        },
    )
    sources = [
        *CENTRAL.joinpath("db/migrations/versions").glob("*.py"),
        ROOT / "agent/schema.sql",
        CENTRAL / "services/central/shared.sql",
        CENTRAL / "services/central/publication.sql",
        ADVISOR / "intelligence/retrieval/release.sql",
        ROOT / "requirements-phase2.txt",
        ADVISOR / "shared/mock_data/rag-review.json",
    ]
    save(
        "checksums.json",
        {
            p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(sources)
        },
    )

    def quote(message):
        return '<blockquote lang="hi">' + escape(message["content"]) + "</blockquote>"

    def citation(version):
        record = next(r for r in journal["publications"] if r["version"] == version)
        task = record["tasks"][0]
        ref = task["ref"]
        return f"""<details><summary>Read the passage used for plan v{version}</summary>
        <p>{escape(task["passage"])}</p><code>Rule {escape(ref["rule"])}<br>Decision {escape(record["decision"])}<br>SHA-256 {escape(ref["passage"])}</code></details>"""

    notice = examples["notice"]
    steps = [
        (
            "alert",
            "18:00 IST",
            "A warning reaches the farmer",
            "The workers and advisor are offline. The warning is already in the inbox and the simulated push sender has attempted delivery.",
            quote(dict(content=notice["title"] + "\n" + notice["body"])),
        ),
        (
            "plan",
            "Plan v1",
            "The worker retrieves supporting evidence",
            "After service recovery, MiniLM retrieves eligible passages and Qwen selects evidence. The central system validates the proposed work before publishing it.",
            quote(original) + citation(1),
        ),
        (
            "preview",
            "Plan v3",
            "What if the pump fails?",
            "Two budget edits brought the plan to v3 and resources to v5. The farmer asks a hypothetical question. The preview changes neither record.",
            quote(messages[3]) + quote(preview),
        ),
        (
            "approval",
            "Decision",
            "The farmer confirms a real failure",
            "The second message reports a breakdown. The signed-in farmer accepts only the proposed change to pump availability.",
            quote(messages[5]) + quote(confirm) + "<strong>Accepted · Message 8</strong>",
        ),
        (
            "revised",
            "Plan v4",
            "The pump task is replaced",
            "Both clients see the same manual alternative. Water stays at 8,000 litres. No work has been charged.",
            quote(replacement) + citation(4),
        ),
        (
            "weather",
            "18:30–21:00",
            "The forecast shifts, escalates and goes stale",
            "The preparation deadline moves one hour earlier. The stale feed leaves the incident open with no active instructions. Fresh withdrawal closes the original thread at 21:00 IST.",
            quote(journal["withdrawal"]),
        ),
        (
            "restore",
            "22:00 IST",
            "A new incident survives a restart",
            "A separate threat opens a new thread. After task completion the database is restored. Three stale socket registrations are cleared, the pending update is delivered and replay leaves one charge.",
            "<strong>Ledger before restore · 1 &nbsp; / &nbsp; After retry · 1</strong>",
        ),
    ]
    cards = "".join(
        f'<article id="{key}"><small>{stamp}</small><div><h2>{title}</h2><p>{copy}</p>{extra}</div></article>'
        for key, stamp, title, copy, extra in steps
    )
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>Frost warning · Local backend replay</title><style>{STYLE}</style>
    <header id="top"><div><small>WINTER CROP PROTECTION &nbsp; / &nbsp; LOCAL SIMULATION</small>
    <h1>One night in Jaipur</h1><p>Recorded backend replay &nbsp; · &nbsp; 18–19 December 2026<br>Fictional weather and interventions. For integration testing only.</p>
    <aside><span><b>{result["inbox"]:.3f} s</b>Warning in inbox</span><span><b>{result["first_reply"]:.3f} s</b>First worker reply</span>
    <span><b>{result["cited_tasks"]}</b>Cited task instances</span></aside></div></header>
    <main><nav><a href="#alert">Warning</a><a href="#preview">Preview</a><a href="#approval">Confirmation</a>
    <a href="#revised">New plan</a><a href="#weather">Withdrawal</a><a href="#restore">Recovery</a></nav>{cards}
    <footer><nav><a href="examples.json">Messages and responses</a><a href="openapi.json">API contract</a>
    <a href="evidence.json">Evidence and timings</a><a href="#top">Back to top</a></nav>
    <p>One measured laptop run. Delivery to a real device and agricultural validity are unverified.</p></footer></main></html>"""
    (out / "replay.html").write_text(html, encoding="utf8")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "phase4-handoff")
    args = parser.parse_args()
    build(args.evidence, args.output)
