from frontend.understand import FarmRouter, resource_focus
from frontend.hybrid import NovaRouter


def test_fallback_conversation():
    router = NovaRouter(None)
    router.calls = 10
    router.backup = FarmRouter()
    def ask(text):
        return router.route(text, [], "en")
    assert ask("How much water do I have left?").intent == "resources"
    assert ask("and workers?").intent == "resources"
    assert resource_focus("and workers?") == "workers"
    assert ask("What should I do first on the farm?").intent == "guidance"
    assert ask("why?").intent == "explain"
    assert ask("I need 1000 litres tomorrow").intent == "clarify"
    proposal = ask("paani bas 1000 ltr he aur pump me dikkat he")
    assert proposal.intent == "change"
    assert proposal.change.water_litres == 1000
    assert proposal.change.pump_available is False
    assert router.calls == 10
