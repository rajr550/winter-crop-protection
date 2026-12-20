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

NOTE = {
    "en": "General information from a small AI model, not an instruction for your farm. Check with your local agriculture officer (KVK).",
    "hi": "यह एक छोटे AI मॉडल की सामान्य जानकारी है, आपके खेत के लिए निर्देश नहीं। अपने कृषि विज्ञान केंद्र (KVK) से पुष्टि करें।",
    "mr": "ही एका छोट्या AI मॉडेलची सामान्य माहिती आहे, तुमच्या शेतासाठी सूचना नाही. कृषी विज्ञान केंद्राकडून (KVK) खात्री करा.",
}
# A few hand-written answers to common winter questions: instant, and in all three languages.
# Checked before the fast path so "how do I protect from frost" gets advice, not the risk card.
FAQ = [
    (
        r"(?:how|kaise|कैसे|कसे|कसा|what to do|kya kare|क्या करें|काय करा).*(?:protect|bacha|बचा|वाचव|save)"
        r"|(?:protect|bacha|बचा|वाचव|save).*(?:frost|pal+a|पाला|पाल्या|दंव|thand|ठंड|थंडी|cold)",
        (
            "On a frost night: give a light irrigation in the evening, because moist soil holds heat. Cover "
            "nursery and young plants with straw, polythene or old sacks, and remove the covers in the morning sun.",
            "पाले की रात में: शाम को हल्की सिंचाई करें, नम मिट्टी गर्मी रोकती है। नर्सरी और छोटे पौधों को पुआल, "
            "पॉलिथीन या पुरानी बोरियों से ढकें और सुबह धूप निकलने पर ढकाव हटा दें।",
            "दंवाच्या रात्री: संध्याकाळी हलके पाणी द्या, ओली माती उष्णता धरून ठेवते. रोपवाटिका आणि लहान रोपे "
            "पेंढा, प्लास्टिक किंवा जुन्या पोत्यांनी झाका आणि सकाळी ऊन आल्यावर आच्छादन काढा.",
        ),
    ),
    (
        r"(?:wheat|gehu|gehun|गेहूं|गेहूँ|गहू).*(?:irrigat|sinchai|सिंचाई|पाणी|पानी|water)"
        r"|(?:irrigat|sinchai|सिंचाई).*(?:wheat|gehu|गेहूं|गेहूँ|गहू)",
        (
            "Give wheat its first irrigation at crown root initiation, about 20–25 days after sowing. It is the "
            "most important irrigation; the later ones depend on your soil and rain.",
            "गेहूं की पहली सिंचाई बुवाई के लगभग 20–25 दिन बाद, ताजमूल (क्राउन रूट) बनने के समय करें। यह सबसे "
            "जरूरी सिंचाई है; बाद की सिंचाई मिट्टी और बारिश पर निर्भर करती है।",
            "गव्हाला पहिले पाणी पेरणीनंतर सुमारे 20–25 दिवसांनी, मुकुटमुळे फुटताना द्या. हे सर्वात महत्त्वाचे पाणी "
            "आहे; पुढची पाणी जमीन आणि पावसावर अवलंबून असतात.",
        ),
    ),
    (
        r"(?:onion|pyaa?z|प्याज|कांदा|कांदे).*(?:store|rakh|रख|साठव|rot|sad|सड)",
        (
            "Dry onions in shade for 1–2 weeks until the necks are dry. Then store them in a dry, airy, shaded "
            "place in thin layers or net bags, and remove soft or sprouting bulbs regularly.",
            "प्याज को 1–2 हफ्ते छाया में सुखाएं जब तक गर्दन सूख न जाए। फिर सूखी, हवादार, छायादार जगह पर पतली परत "
            "या जालीदार थैलों में रखें और नरम या अंकुरित प्याज निकालते रहें।",
            "कांदे 1–2 आठवडे सावलीत सुकवा, मान पूर्ण वाळेपर्यंत. नंतर कोरड्या, हवेशीर, सावलीच्या जागी पातळ थरात "
            "किंवा जाळीच्या पिशव्यांत साठवा आणि मऊ किंवा कोंब आलेले कांदे काढत राहा.",
        ),
    ),
    (
        r"aphid|mahu|माहू|मावा|(?:mustard|sarson|सरसों|मोहरी).*(?:pest|keet|keed|कीट|कीड|insect)",
        (
            "Aphids (mahu) on mustard multiply in cold, cloudy weather. Check the shoot tips twice a week and "
            "remove badly infested tips. Ask your KVK before any spray, because bees visit mustard flowers.",
            "ठंडे, बादल वाले मौसम में सरसों पर माहू तेजी से बढ़ता है। हफ्ते में दो बार शाखाओं के सिरे देखें और "
            "ज्यादा प्रभावित सिरे तोड़ दें। छिड़काव से पहले KVK से पूछें, क्योंकि फूलों पर मधुमक्खियां आती हैं।",
            "थंड, ढगाळ हवामानात मोहरीवर मावा झपाट्याने वाढतो. आठवड्यातून दोनदा शेंडे तपासा आणि जास्त "
            "प्रादुर्भाव असलेले शेंडे काढा. फवारणीपूर्वी KVK ला विचारा, कारण फुलांवर मधमाश्या येतात.",
        ),
    ),
    (
        r"insurance|bima|बीमा|विमा|compensation|muawaz|मुआवज|नुकसान भरपाई",
        (
            "If your crop is insured under the Pradhan Mantri Fasal Bima Yojana (PMFBY), report crop damage "
            "quickly, within 72 hours, through the Crop Insurance app, your bank or the insurance company.",
            "अगर आपकी फसल प्रधानमंत्री फसल बीमा योजना (PMFBY) में बीमित है, तो नुकसान की सूचना 72 घंटे के भीतर "
            "Crop Insurance ऐप, अपने बैंक या बीमा कंपनी को दें।",
            "तुमचे पीक प्रधानमंत्री पीक विमा योजनेत (PMFBY) विमित असल्यास, नुकसानीची माहिती 72 तासांच्या आत "
            "Crop Insurance ॲप, तुमची बँक किंवा विमा कंपनीला द्या.",
        ),
    ),
    (
        r"helpline|kisan call|call cent|किसान कॉल|whom (?:to|should i) (?:call|contact)|kisko (?:call|phone)",
        (
            "Call the Kisan Call Centre on 1800-180-1551 (free) for farm advice in your language. Your nearest "
            "Krishi Vigyan Kendra (KVK) can also help.",
            "अपनी भाषा में खेती की सलाह के लिए किसान कॉल सेंटर 1800-180-1551 (निःशुल्क) पर कॉल करें। नजदीकी "
            "कृषि विज्ञान केंद्र (KVK) भी मदद कर सकता है।",
            "तुमच्या भाषेत शेती सल्ल्यासाठी किसान कॉल सेंटर 1800-180-1551 (मोफत) वर फोन करा. जवळचे कृषी "
            "विज्ञान केंद्र (KVK) देखील मदत करू शकते.",
        ),
    ),
]
FAQ_NOTE = {
    "en": "General guidance. Check with your local Krishi Vigyan Kendra (KVK) for your crop and area.",
    "hi": "सामान्य जानकारी। अपनी फसल और क्षेत्र के लिए नजदीकी कृषि विज्ञान केंद्र (KVK) से पुष्टि करें।",
    "mr": "सामान्य माहिती. तुमच्या पिकासाठी आणि भागासाठी जवळच्या कृषी विज्ञान केंद्राकडून (KVK) खात्री करा.",
}
LANGUAGE = {"en": "English", "hi": "Hindi (Devanagari)", "mr": "Marathi (Devanagari)"}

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
        self.general = None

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

    def answer(self, text, lang):
        """Two or three sentences of general farming information, or None."""
        key = ("answer", lang, text)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        schema = {
            "type": "object",
            "properties": {"answer": {"type": "string", "maxLength": 400}},
            "required": ["answer"],
            "additionalProperties": False,
        }
        prompt = (
            "<|im_start|>system\nYou are FarmSaathi, a helper for small farmers in Rajasthan, India, "
            "during winter. Answer the farmer's question in 2 or 3 short, simple sentences of general, "
            "widely accepted farming information. Do not give pesticide or chemical doses, prices or "
            "guarantees. If the question is not about farming, crops, animals or "
            "weather, do not answer it: say only that you help with farm questions. Reply in " + LANGUAGE.get(lang, "English") + ". Return only JSON."
            "<|im_end|>\n<|im_start|>user\n" + text + "<|im_end|>\n<|im_start|>assistant\n"
        )
        out = generate(self.folder, prompt, schema, tokens=200, context=2048, timeout=40)
        reply = " ".join(parse(out)["answer"].split())
        result = reply + "\n\n" + NOTE.get(lang, NOTE["en"]) if reply else None
        self.cache[key] = result
        if len(self.cache) > 256:
            self.cache.popitem(last=False)
        return result

    def route(self, text, history, lang):
        self.source = "commands"
        self.general = None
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
        if decision.intent == "clarify" and re.search(QUESTION, s):
            for pattern, answers in FAQ:
                if re.search(pattern, s):
                    i = {"en": 0, "hi": 1, "mr": 2}.get(lang, 0)
                    self.source = "faq"
                    self.general = answers[i] + "\n\n" + FAQ_NOTE[("en", "hi", "mr")[i]]
                    self.last = "help"
                    return Decision(intent="help")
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
            off_topic = re.search(r"joke|song|poem|story|movie|film|cricket|match|game|politic|shayari|chutkula|गाना|मजाक|विनोद", s)
            if self.folder and self.source in ("qwen", "cache") and lang == "en" and not off_topic:
                try:
                    self.general = self.answer(text.strip()[:600], lang if lang in NOTE else "en")
                except Exception:  # slow or unavailable model: the help menu still answers
                    self.general = None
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
