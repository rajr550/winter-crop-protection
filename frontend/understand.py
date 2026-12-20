"""Bounded local language understanding. Only Central can authorize writes."""

import json
import re
from collections import OrderedDict

from agent.commands import Commands
from agent.contracts import Decision
from intelligence.retrieval.local_models import generate, parse

# Common questions answered without the model: (pattern, topic). Checked only for questions,
# after the exact command parser, so reported changes still go through interpret().
QUICK = [
    (r"how cold|temperature|temp\b|weather|thand|ठंड|ठंडी|तापमान|हवामान|थंडी|mausam|मौसम", "weather"),
    (r"what (?:should|do|can) i do|next step|which (?:plot|field|task)|first|(?:shall|should) i (?:water|irrigate|cover|protect|start)|kya karu|plan|pehle|kaunsa kaam|kya kaam|योजना|काय करू|क्या करूँ|पहले|आधी", "plan"),
    (r"frost|pala\b|paala|पाला|पाले|दंव|दव |cold wave|शीतलहर|danger|at risk|\brisk|\bsafe\b|\bok\b|okay|\bfine\b|damage|khatra|nuksan|खतरा|नुकसान|धोका", "risk"),
    (r"how much|how many|kitna|kitni|kitne|किती|कितना|कितनी|left|remaining|bacha|बचा|शिल्लक", "resources"),
]
QUESTION = r"\?|\b(how|what|when|why|which|is|are|will|can|could|kitna|kitni|kab|kya|kaun|kaunsa|kaise|should|shall|do|does)\b|कित|क्या|कब|कौन|कधी|काय|कोणत"

TOPICS = [
    "weather",
    "risk",
    "resources",
    "plan",
    "explain",
    "guidance",
    "clarify",
    "pump_failed",
    "pump_restored",
    "power_outage",
    "water",
    "workers",
    "budget",
    "electricity",
    "covers",
    "preview_pump",
]
UNITS = {
    "water": r"water|pa+[n]+i|lit(?:re|er)s?|ltr|पानी|पाणी|लीटर|लिटर",
    "workers": r"worker|labou?r|mazdoor|मजदूर|मज़दूर|कामगार",
    "budget": r"budget|rupee|inr|\brs\b|₹|बजट|बजेट|रुपये",
    "electricity": r"power|electricity|bijli|बिजली|वीज",
    "covers": r"covers?|आवरण|आच्छादन",
}


def resource_focus(text):
    s = text.casefold()
    matched = [key for key, pattern in UNITS.items() if re.search(pattern, s)]
    if re.search(r"pump|पंप", s):
        matched.append("pump_available")
    if len(matched) != 1:
        return None
    return {"water": "water_litres", "budget": "budget_inr",
            "covers": "protective_cover_acres", "electricity": "electricity_hours"}.get(matched[0], matched[0])


class FarmRouter:
    def __init__(self, folder=None):
        self.folder = folder
        self.commands = Commands()
        self.calls = 0
        self.last = "plan"
        self.source = "commands"
        self.cache = OrderedDict()

    def quick(self, s):
        if not re.search(QUESTION, s):
            return None
        for pattern, topic in QUICK:
            if re.search(pattern, s):
                return topic
        return None

    def classify(self, text):
        if text in self.cache:
            self.cache.move_to_end(text)
            self.source = "cache"
            return self.cache[text]
        topic = self._classify(text)
        self.cache[text] = topic
        if len(self.cache) > 256:
            self.cache.popitem(last=False)
        return topic

    def _classify(self, text):
        schema = {
            "type": "object",
            "properties": {"topic": {"type": "string", "enum": TOPICS}},
            "required": ["topic"],
            "additionalProperties": False,
        }
        prompt = (
            "<|im_start|>system\nClassify one farmer message in English, Hindi, Marathi or Hinglish. "
            "Use weather for temperature, risk for frost timing, resources for current supplies, "
            "plan for what to do next, explain for why a task, preview_pump for hypothetical pump problems. "
            "Only use water, workers, budget, electricity, covers for reported new totals. "
            "pump_failed, pump_restored and power_outage require explicit reports. "
            "If unsure, unrelated or missing information choose clarify. Return only JSON."
            "<|im_end|>\n<|im_start|>user\n"
            + json.dumps(text, ensure_ascii=False)
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        out = generate(self.folder, prompt, schema, tokens=32, context=2048, timeout=25)
        topic = parse(out)["topic"]
        if topic not in TOPICS:
            raise ValueError()
        self.calls += 1
        self.source = "qwen"
        return topic

    def route(self, text, history, lang):
        self.source = "commands"
        s = " ".join(text.casefold().split())
        decision = self.commands.route(text, history, lang)
        if re.fullmatch(r"(why|why that|how come|kyun|kyu|क्यों|का)[?!.]*", s):
            decision = Decision(intent="explain" if self.last in ("plan", "guidance", "explain") else "clarify")
            self.last = decision.intent
            return decision
        if self.last == "resources" and resource_focus(s) and re.fullmatch(
            r"(and |what about |aur |और |आणि )(?:workers?|water|budget|power|pump|covers?|paani|पानी|पाणी|कामगार|मजदूर|पंप)[?!.]*", s
        ):
            return Decision(intent="resources")
        if re.fullmatch(
            r"(?:what (?:should|do|can) i do(?: first| next| now)?(?: on (?:my|the) farm)?|"
            r"(?:ab |pehle )?kya karu[n]?|अब क्या करूँ|आता काय करू|पुढे काय करू)[?!.]*", s
        ):
            decision = Decision(intent="guidance")
        if resource_focus(s) and re.search(r"how much|how many|kitna|kitne|kitni|कित", s) and not re.search(r"need|require|should|चाहिए|पाहिजे", s):
            decision = Decision(intent="resources")
        if decision.intent == "clarify":
            topic = self.quick(s)
            if topic:
                self.source = "quick"
            elif self.folder and len(s) <= 600:
                try:
                    topic = self.classify(s)
                except Exception:  # model unavailable or slow: fall back to the safe parser
                    topic = "clarify"
                    self.source = "fallback"
            else:
                topic = "clarify"
            decision = self.interpret(s, topic, history, lang)
            if decision.intent == "change" and re.search(r"\b(yesterday|tomorrow|maybe|might|would|had|need|want|require|if|shayad|chahiye|kal)\b|चाहिए|कल |काल |उद्या|पाहिजे", s):
                decision = Decision(intent="clarify")
        if decision.intent == "clarify" and not resource_focus(s) and not re.search(r"\d", s):
            # Not a resource report we could half-read: show what the assistant can answer
            # instead of asking for amounts and units.
            decision = Decision(intent="help")
        self.last = decision.intent
        return decision

    def interpret(self, s, topic, history, lang):
        command = lambda c: self.commands.route(c, history, lang)
        if re.search(r"\b(what if|suppose|agar|if my)\b|अगर|जर ", s):
            return (
                command("what if pump failed")
                if re.search("pump|पंप", s)
                else Decision(intent="clarify")
            )
        question = re.search(
            r"\?|\b(how|what|when|why|can|could|kitna|kitni|kab|should)\b|कित|क्या|कब", s
        )
        if (
            re.search(r"frost|पाला|पाले|दव ", s)
            and question
            and re.search("when|time|risk|kab|कब|कधी", s)
        ):
            return Decision(intent="risk")
        if (
            question
            and re.search(r"how much|how many|kitna|kitni|कित", s)
            and any(re.search(rx, s) for rx in UNITS.values())
        ):
            return Decision(intent="resources")
        if not question and not re.search(
            r"\b(not broken|no problem|without|less than|more than|absent|used|spent|lost|minus|left yesterday)\b|नहीं है दिक्कत|[-–]\s*\d",
            s,
        ):
            numbers = re.findall(r"\d+(?:\.\d+)?", s.replace(",", ""))
            parts = []
            fields = [k for k, rx in UNITS.items() if re.search(rx, s)]
            if (
                len(numbers) == 1
                and len(fields) == 1
                and not re.search(r"gallons?|miles?|minutes?|kilo|percent|%", s)
            ):
                parts.append(fields[0] + " " + numbers[0])
            if re.search("pump|पंप", s):
                if re.search(
                    "dikkat|kharab|broken|stopped|failed|isn.t working|not working|won.t start|बंद|खराब|बिघड",
                    s,
                ):
                    parts.append("pump failed")
                elif topic == "pump_restored" and re.search("again|fixed|restored|ठीक|चालू", s):
                    parts.append("pump restored")
            if re.search(r"power cut|no electricity|power is out|bijli nahi|बत्ती गुल|वीज नाही", s):
                parts.append("power outage")
            if parts and (not numbers or len(numbers) == 1 and len(fields) == 1):
                return command(", ".join(parts))
        if topic in ("weather", "risk", "resources", "plan", "explain", "guidance", "clarify"):
            return Decision(intent=topic)
        return Decision(intent="clarify")
