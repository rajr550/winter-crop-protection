"""Grounded replies. Only the evidence service supplies intervention text."""

from datetime import datetime, timedelta, timezone

COPY = {
    "grounded": ("Advisory sources", "सलाह के स्रोत", "सल्ल्याचे स्रोत"),
    "profile": ("Language and area", "भाषा और क्षेत्र", "भाषा व परिसर"),
    "acres": ("acres", "एकड़", "एकर"),
    "help": (
        "I can help with the weather, frost risk, your plan and tasks, and your water, workers, pump, power "
        "and budget. Try “Will frost come tonight?”, “What should I do first?”, “How much water is left?” "
        "or report a change like 'water 2000, workers 2' or 'task 1 failed'.",
        "मैं मौसम, पाले का खतरा, योजना और काम, और पानी, मजदूर, पंप, बिजली व बजट में मदद कर सकता हूँ। "
        "जैसे: “आज रात पाला पड़ेगा?”, “पहले क्या करूँ?”, “कितना पानी बचा है?” या 'पानी 2000, मजदूर 2'।",
        "मी हवामान, दंवाचा धोका, योजना व कामे, आणि पाणी, कामगार, पंप, वीज व बजेट याबद्दल मदत करू शकतो. "
        "उदा. “आज रात्री दंव पडेल का?”, “आधी काय करू?”, “किती पाणी शिल्लक आहे?” किंवा 'पाणी 2000, कामगार 2'.",
    ),
    "unavailable": (
        "The assistant is temporarily unavailable. Please try again.",
        "सहायक अभी उपलब्ध नहीं है। फिर से कोशिश करें।",
        "सहाय्यक सध्या उपलब्ध नाही. पुन्हा प्रयत्न करा.",
    ),
    "unknown": (
        "Current weather is missing or stale. I cannot verify a new plan.",
        "मौसम की जानकारी पुरानी है या उपलब्ध नहीं है। नई योजना की पुष्टि नहीं कर सकता।",
        "हवामानाची माहिती जुनी आहे किंवा उपलब्ध नाही. नवीन योजना पडताळता येत नाही.",
    ),
    "evidence": (
        "I cannot verify an action for this crop and stage. Check the crop stage and local advisory.",
        "इस फसल और अवस्था के लिए उपाय की पुष्टि नहीं हुई। फसल की अवस्था और स्थानीय सलाह जाँचें।",
        "या पिकासाठी आणि अवस्थेसाठी उपाय पडताळता आला नाही. पिकाची अवस्था आणि स्थानिक सल्ला तपासा.",
    ),
    "closed": (
        "This weather incident has ended. Its plan is inactive.",
        "मौसम की चेतावनी समाप्त हो गई है। इसकी योजना अब सक्रिय नहीं है।",
        "हवामानाचा इशारा संपला आहे. ही योजना आता सक्रिय नाही.",
    ),
    "none": (
        "No current protection plan.",
        "अभी कोई सक्रिय सुरक्षा योजना नहीं है।",
        "सध्या सक्रिय संरक्षण योजना नाही.",
    ),
    "decline": ("No change made.", "कोई बदलाव नहीं किया गया।", "बदल केला नाही."),
    "same": (
        "That value is already saved.",
        "यह जानकारी पहले से दर्ज है।",
        "ही माहिती आधीच नोंदवली आहे.",
    ),
    "expired": (
        "This request is no longer valid. Please report the current value again.",
        "यह अनुरोध अब मान्य नहीं है। वर्तमान जानकारी फिर से बताएं।",
        "ही विनंती आता वैध नाही. सध्याची माहिती पुन्हा सांगा.",
    ),
    "confirm": ("Save this change?", "क्या यह बदलाव दर्ज करें?", "हा बदल नोंदवायचा का?"),
    "saved": ("Resource updated.", "संसाधन की जानकारी बदल दी गई है।", "साधनाची माहिती बदलली आहे."),
    "changed": (
        "The records changed. Please check the latest details.",
        "जानकारी बदल गई है। नई स्थिति जाँचें।",
        "माहिती बदलली आहे. नवीन स्थिती तपासा.",
    ),
    "risk": ("Frost risk", "पाले का खतरा", "दंवाचा धोका"),
    "start": ("Expected start", "संभावित शुरुआत", "अपेक्षित सुरुवात"),
    "due": ("Pending tasks", "बाकी काम", "बाकी कामे"),
    "done": ("No pending tasks.", "कोई काम बाकी नहीं है।", "काम बाकी नाही."),
    "simulation": ("SIMULATION", "परीक्षण", "चाचणी"),
    "pump_available": ("Pump available", "पंप उपलब्ध", "पंप उपलब्ध"),
    "workers": ("Workers", "मज़दूर", "कामगार"),
    "water_litres": ("Water (L)", "पानी (लीटर)", "पाणी (लिटर)"),
    "protective_cover_acres": ("Cover (acres)", "आवरण (एकड़)", "आच्छादन (एकर)"),
    "budget_inr": ("Budget (₹)", "बजट (₹)", "बजेट (₹)"),
    "electricity_hours": ("Electricity (hours)", "बिजली (घंटे)", "वीज (तास)"),
    "yes": ("Yes", "हाँ", "होय"),
    "no": ("No", "नहीं", "नाही"),
    "UNKNOWN": ("unknown", "अज्ञात", "अज्ञात"),
    "LOW": ("low", "कम", "कमी"),
    "MODERATE": ("moderate", "मध्यम", "मध्यम"),
    "HIGH": ("high", "अधिक", "जास्त"),
    "CRITICAL": ("critical", "अत्यंत गंभीर", "अत्यंत गंभीर"),
    "clarify": (
        "Please specify exact available amounts with units, or name the unavailable equipment.",
        "कृपया उपलब्ध मात्रा इकाई सहित या खराब उपकरण का नाम बताएं।",
        "कृपया उपलब्ध प्रमाण एककासह किंवा बंद उपकरणाचे नाव सांगा.",
    ),
    "cheaper": ("Cost below", "इससे कम खर्च", "यापेक्षा कमी खर्च"),
    "price_unknown": (
        "I cannot verify a lower price. Please specify a budget in rupees.",
        "कम लागत की पुष्टि नहीं हुई। रुपये में बजट बताएं।",
        "कमी खर्चाची खात्री नाही. बजेट रुपयांत सांगा.",
    ),
    "which_task": (
        "Which pending task? Include its number, e.g. 'task 2 failed'.",
        "कौन सा काम? कृपया काम का नंबर बताएं।",
        "कोणते काम? कृपया कामाचा क्रमांक सांगा.",
    ),
    "missing": (
        "Please add the crop and growth stage to the farm record for",
        "खेत में फसल और उसकी अवस्था दर्ज करें",
        "शेतात पीक आणि त्याची अवस्था नोंदवा",
    ),
    "preview": (
        "What-if only. Nothing saved.",
        "केवल अनुमान। कोई बदलाव नहीं हुआ।",
        "केवळ अंदाज. बदल केले नाहीत.",
    ),
    "reset": ("Temporary limits cleared.", "अस्थायी सीमाएँ हटा दी गईं।", "तात्पुरत्या मर्यादा काढल्या."),
    "overdue": (
        "A task deadline has passed.",
        "एक काम की समय सीमा बीत गई।",
        "एका कामाची वेळ निघून गेली आहे.",
    ),
    "request_replan": (
        "Request a new plan with 'replan'.",
        "नई योजना के लिए 'replan' लिखें।",
        "नवीन योजनेसाठी 'replan' लिहा.",
    ),
    "time_up": (
        "Your time window ended. Give a new time limit or reset limits.",
        "आपका समय बीत गया। नई समय सीमा बताएं।",
        "वेळ संपली. नवीन वेळ सांगा.",
    ),
    "no_fit": (
        "I couldn't verify a feasible alternative. Check the limits and local advisory.",
        "उपयुक्त विकल्प नहीं मिला। सीमाएँ और स्थानीय सलाह जाँचें।",
        "योग्य पर्याय मिळाला नाही. मर्यादा आणि स्थानिक सल्ला तपासा.",
    ),
    "finish": ("Finish by", "समय सीमा", "अंतिम वेळ"),
    "avoid": ("Exclude", "वर्जित", "वगळा"),
    "cost": ("Estimated cost", "अनुमानित खर्च", "अंदाजित खर्च"),
    "uncovered": ("No pending action for", "इनके लिए कोई काम तय नहीं", "यासाठी काम ठरलेले नाही"),
    "remaining": ("Remaining risks", "शेष जोखिम", "उरलेले धोके"),
    "end": ("Expected end", "संभावित अंत", "अपेक्षित समाप्ती"),
    "hazard": ("Weather risk", "मौसम का खतरा", "हवामानाचा धोका"),
    "EARLIER_ONSET": ("Earlier onset", "जल्दी शुरुआत", "लवकर सुरुवात"),
    "TEMPERATURE_DROP": ("Temperature drop", "तापमान में गिरावट", "तापमानात घट"),
    "COLD_WAVE": ("Cold wave", "शीत लहर", "थंडीची लाट"),
    "EXTENDED_FROST": ("Extended frost", "लंबा पाला", "दीर्घकाळ दंव"),
    "FROST_ESCALATED": ("Frost risk increased", "पाले का खतरा बढ़ा", "दंवाचा धोका वाढला"),
    "RAIN": ("Rain", "बारिश", "पाऊस"),
    "HEAVY_RAIN": ("Heavy rain", "भारी बारिश", "मुसळधार पाऊस"),
}


def local(value):
    return (
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        .astimezone(timezone(timedelta(hours=5, minutes=30)))
        .strftime("%d/%m %H:%M IST")
    )


class Words:
    def __init__(self, lang):
        self.lang = lang
        self.index = ("en", "hi", "mr").index(lang)

    def __call__(self, key):
        return COPY[key][self.index]

    def resource(self, values):
        def show(v):
            if isinstance(v, bool):
                return self("yes" if v else "no")
            return f"{v:g}" if isinstance(v, float) else str(v)

        return ", ".join(f"{self(k)} — {show(v)}" for k, v in values.items() if k in COPY)

    def weather(self, weather):
        source = weather["source"]
        time = local(weather["updated_at"])
        if weather["stale"] or not weather.get("current"):
            return f"{self('unknown')} ({source}, {time})"
        lines = [f"{weather['current']['temperature_c']} °C ({source}, {time})"]
        for hour in (weather.get("hourly_forecast") or [])[:12]:
            if hour.get("time") and hour.get("temperature_c") is not None:
                lines.append(f"{local(hour['time'])} — {hour['temperature_c']} °C")
        return "\n".join(lines)

    def risk(self, risk, codes=()):
        start = risk.get("expected_start")
        end = risk.get("expected_end")
        extra = ", ".join(self(k) for k in codes if k != "FROST")
        return (
            self("risk" if risk.get("hazard_type", "FROST") == "FROST" else "hazard")
            + " — "
            + self(risk["severity"])
            + (" (" + extra + ")" if extra else "")
            + (f". {self('start')} — {local(start)}." if start else ".")
            + (f" {self('end')} — {local(end)}." if end else "")
        )

    def plot_name(self, p):
        return f"{p.get('crop') or '?'} #{p['plot_id'][-6:]}"

    def plot_risks(self, risk, plots):
        levels = {p["plot_id"]: p["risk_level"] for p in risk["plot_assessments"]}
        return "\n" + "\n".join(
            f"{self.plot_name(p)} — {self(levels.get(p['plot_id'], 'UNKNOWN'))}" for p in plots
        )

    def limits(self, limits):
        items = []
        if "finish_by" in limits:
            items.append(self("finish") + " " + local(limits["finish_by"]))
        if "cost_below_inr" in limits:
            items.append(self("cheaper") + " ₹" + str(limits["cost_below_inr"]))
        for item in limits.get("exclude_equipment", []):
            items.append(self("avoid") + " " + item)
        for item in limits.get("excluded_tasks", []):
            items.append(self("avoid") + " #" + item["plot_id"][-6:] + " " + item["action"])
        return "".join("\n" + s for s in items)

    def summary(self, plan, tasks, snapshot, explain):
        plots = {p["plot_id"]: p for p in snapshot["plots"]}
        levels = {p["plot_id"]: p["risk_level"] for p in snapshot["risk"]["plot_assessments"]}
        lines = [self("due") if tasks else self("done")]
        if snapshot["constraints"]:
            lines.append(self.limits(snapshot["constraints"]).strip())
        for t in sorted(tasks, key=lambda x: x["priority"]):
            p = plots[t["plot_id"]]
            lines.append(
                f"{t['priority']}. {self.plot_name(p)} — {t['action']} ({local(t['deadline'])})"
            )
            if explain:
                lines.append(
                    f"   {p['growth_stage']} · {self(levels[p['plot_id']])} · {t['reason']}"
                )
                lines.append("   " + ", ".join(r["source"] for r in t["references"]))
            if t["required_resources"]:
                lines.append("   " + self.resource(t["required_resources"]))
        if plan.get("estimated_cost_inr") is not None:
            lines.append(f"{self('cost')} ₹{plan['estimated_cost_inr']:g}")
        uncovered = set(plots) - {
            t["plot_id"] for t in plan["tasks"] if t["status"] in ("PENDING", "COMPLETED")
        }
        if uncovered and not explain:
            lines.append(
                self("uncovered")
                + " — "
                + ", ".join(self.plot_name(plots[p]) for p in sorted(uncovered))
            )
        if plan.get("remaining_risks"):
            lines.append(self("remaining") + " — " + ", ".join(plan["remaining_risks"]))
        return "\n".join(lines)
