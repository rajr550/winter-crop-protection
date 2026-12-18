"""Grounded replies. Only the evidence service supplies intervention text."""

from datetime import datetime, timedelta, timezone

COPY = {
    "help": (
        "Ask about frost, weather, resources or your plan. Report one resource change at a time.",
        "पाला, मौसम, संसाधन या योजना के बारे में पूछें। एक बार में एक बदलाव बताएं।",
        "दंव, हवामान, साधने किंवा योजनेबद्दल विचारा. एकावेळी एक बदल सांगा.",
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
        "This frost incident has ended. Its plan is inactive.",
        "पाले की घटना समाप्त हो गई है। इसकी योजना अब सक्रिय नहीं है।",
        "दंवाची घटना संपली आहे. ही योजना आता सक्रिय नाही.",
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
            return str(v)

        return ", ".join(f"{self(k)} — {show(v)}" for k, v in values.items() if k in COPY)

    def weather(self, weather):
        source = weather["source"]
        time = local(weather["updated_at"])
        if weather["stale"] or not weather.get("current"):
            return f"{self('unknown')} ({source}, {time})"
        return f"{weather['current']['temperature_c']} °C ({source}, {time})"

    def risk(self, risk):
        start = risk.get("expected_start")
        return (
            self("risk")
            + " — "
            + self(risk["severity"])
            + (f". {self('start')} — {local(start)}." if start else ".")
        )

    def tasks(self, tasks, plots):
        names = {p["plot_id"]: p["crop"] for p in plots}
        pending = [t for t in tasks if t["status"] == "PENDING"]
        if not pending:
            return self("done")
        return (
            self("due")
            + "\n"
            + "\n".join(
                f"{t['priority']}. {names[t['plot_id']]} — {t['action']} ({local(t['deadline'])})"
                for t in pending
            )
        )
