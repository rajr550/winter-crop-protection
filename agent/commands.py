"""Strict command parser for offline or low-connectivity deployments.

No partial matches. Free-form interpretation belongs to the configured model.
"""

import re

from .contracts import Decision

INTENTS = {
    "weather": "weather",
    "मौसम": "weather",
    "हवामान": "weather",
    "risk": "risk",
    "mausam": "weather",
    "mausam kaisa hai?": "weather",
    "aur paani?": "resources",
    "kitna paani hai?": "resources",
    "paani kitna hai?": "resources",
    "ab kya karu?": "guidance",
    "which crop first?": "explain",
    "जोखिम": "risk",
    "धोका": "risk",
    "plan": "plan",
    "योजना": "plan",
    "resources": "resources",
    "संसाधन": "resources",
    "साधने": "resources",
    "guidance": "guidance",
    "reset limits": "reset",
    "replan": "replan",
    "help": "help",
}
FIELDS = {
    "water_litres": (r"water|पानी|पाणी", r"l|litres?|liters?|लीटर|लिटर"),
    "workers": (r"workers?|labourers?|मजदूर|कामगार", ""),
    "protective_cover_acres": (r"covers?|आवरण|आच्छादन", r"acres?|एकड़|एकर"),
    "electricity_hours": (r"electricity|power|बिजली|वीज", r"h|hours?|घंटे|तास"),
    "budget_inr": (r"budget|बजट|बजेट", r"inr|rupees?|रुपये"),
}
SWITCHES = {
    "pump failed": ("pump_available", False),
    "pump broken": ("pump_available", False),
    "pump fixed": ("pump_available", True),
    "pump restored": ("pump_available", True),
    "मेरा पानी का पंप खराब हो गया है": ("pump_available", False),
    "पंप बंद आहे": ("pump_available", False),
    "power outage": ("electricity_hours", 0),
    "no electricity": ("electricity_hours", 0),
    "electricity outage": ("electricity_hours", 0),
    "pump has stopped working": ("pump_available", False),
    "pump is broken": ("pump_available", False),
    "pump kharab hai": ("pump_available", False),
    "pump bhi kharab hai": ("pump_available", False),
    "pump theek hai": ("pump_available", True),
    "bijli nahi hai": ("electricity_hours", 0),
    "no water": ("water_litres", 0),
    "no workers": ("workers", 0),
    "no covers": ("protective_cover_acres", 0),
}


class Commands:
    def route(self, text, history, lang):
        try:
            text = " ".join(text.casefold().strip().split())
            if text in ("why?", "why that one?", "kyun?", "क्यों?", "का?"):
                prior = next((m for m in reversed(history) if m["type"] == "AGENT_MESSAGE"), {})
                if prior.get("plan_id"):
                    numbers = re.findall(r"^(\d+)\. ", prior.get("content", ""), re.M)
                    if len(numbers) == 1:
                        return Decision(intent="explain", task_number=int(numbers[0]))
                    return Decision(intent="explain")
                return Decision(intent="clarify")
            return parse(text)
        except ValueError:
            return Decision(intent="clarify")


def put(d, k, v):
    if k in d:
        raise ValueError("duplicate")
    d[k] = v


def parse(text):
    if text in INTENTS:
        return Decision(intent=INTENTS[text])
    if match := re.fullmatch(r"guidance (general|water|covers|equipment|timing|priority)", text):
        return Decision(intent="guidance", topic=match[1])
    if match := re.fullmatch(r"(?:why|explain|क्यों|का)(?: (\d+))?", text):
        return Decision(intent="explain", task_number=int(match[1]) if match[1] else None)
    # An incident preference can be reset without changing farm inventory.
    if text in ("avoid pump for now", "अभी पंप का उपयोग न करें", "सध्या पंप वापरू नका"):
        return Decision(intent="replan", equipment_down="pump")
    # Hypotheticals are read-only even when they contain a failure phrase.
    if text in ("अगर पंप खराब हो जाए तो?", "पंप बंद झाला तर?", "what if the pump fails?"):
        text = "what if pump failed"
    preview = text.startswith(("what if ", "preview "))
    if preview:
        text = re.sub(r"^(what if|preview) ", "", text).removesuffix("?")
    values, opts = {}, {}
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    numbers = {
        "one": "1",
        "two": "2",
        "three": "3",
        "four": "4",
        "five": "5",
        "six": "6",
        "seven": "7",
        "eight": "8",
        "nine": "9",
        "ten": "10",
    }
    text = re.sub(r"\b(" + "|".join(numbers) + r")\b", lambda m: numbers[m[0]], text)
    text = re.sub(r",\s+and ", ", ", text)
    for part in re.split(r"[,;]|\s+(?:and|aur)\s+", text):
        part = part.strip().removesuffix(".")
        part = re.sub(r"^(?:i have |we have |my )?(?:only )?", "", part)
        part = re.sub(
            r"^(?:mere paas |mere pas )?(?:sirf )?(\d+) (?:litre|liter|litres|liters|l) (?:pani|paani) hai$",
            r"water \1 l",
            part,
        )
        part = re.sub(r"^(?:i cannot spend more than|i can spend up to) ", "budget ", part)
        part = re.sub(
            r"^(?:power|electricity) (?:will be |is )?available for ", "electricity ", part
        )
        part = re.sub(r"^(\d+(?:\.\d+)?) (?:litres?|liters?) (?:of )?water$", r"water \1 l", part)
        part = re.sub(r"^(\d+) workers?$", r"workers \1", part)
        part = re.sub(r"^(\d+) workers? (?:is |are )?absent$", r"\1 workers absent", part)
        part = re.sub(r"^(\d+(?:\.\d+)?) acres? of covers$", r"covers \1 acres", part)
        part = re.sub(
            r"^i (?:cannot|can't) (?:do|complete) task (\d+)$", r"task \1 infeasible", part
        )
        part = re.sub(r"^i reject task (\d+)$", r"task \1 rejected", part)
        part = re.sub(r"^i missed task (\d+)$", r"task \1 missed", part)
        if part in SWITCHES:
            put(values, *SWITCHES[part])
        elif part in ("cheaper", "cheaper alternative", "सस्ता विकल्प", "स्वस्त पर्याय"):
            put(opts, "cheaper", True)
        elif match := re.fullmatch(
            r"(?:time|समय|वेळ) (\d+)\s*(min|minutes?|h|hours?|मिनट|मिनिटे|घंटे|तास)", part
        ):
            put(
                opts,
                "available_minutes",
                int(match[1]) * (60 if match[2] in ("h", "hour", "hours", "घंटे", "तास") else 1),
            )
        elif match := re.fullmatch(
            r"(sprayer|tractor|heater|generator|irrigation line) (?:failed|broken)", part
        ):
            put(opts, "equipment_down", match[1].replace(" ", "_"))
        elif match := re.fullmatch(r"task(?: (\d+))? (rejected|failed|infeasible|missed)", part):
            if match[1]:
                put(opts, "task_number", int(match[1]))
            put(opts, "feedback", match[2])
        elif match := re.fullmatch(r"(\d+) workers? (absent|joined)", part):
            put(opts, "workers_delta", int(match[1]) * (-1 if match[2] == "absent" else 1))
        else:
            for field, (names, units) in FIELDS.items():
                currency = "₹?" if field == "budget_inr" else ""
                if match := re.fullmatch(
                    rf"(?:{names}) {currency}(\d+(?:\.\d+)?)\s*(?:{units})?", part
                ):
                    put(values, field, int(match[1]) if field == "workers" else float(match[1]))
                    break
            else:
                raise ValueError("unknown command")
    intent = "preview" if preview else "change" if values or opts.get("workers_delta") else "replan"
    return Decision(intent=intent, change=values, **opts)
