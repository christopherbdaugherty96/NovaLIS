from dataclasses import asdict

from src.conversation import shared_interpretation
from src.conversation.shared_interpretation import Intent, ShadowSession, correlation_id


def test_shadow_correlates_completed_foreground_evidence_only():
    rows = []
    session = ShadowSession(rows.append)
    session.start("What's on my calendar today?", "ui-turn-1-1")
    session.mark(Intent.CALENDAR, presented=True)
    session.complete("ui-turn-1-9")
    assert not rows
    session.complete("ui-turn-1-1")
    session.start("Which is my earliest event?", "ui-turn-1-2")
    session.mark(Intent.FIRST_EVENT, retain=True)
    session.complete()
    assert rows[-1].proposed.reference == rows[0].presented == rows[-1].presented

    session.start("What goals am I tracking?", "ui-turn-1-3")
    session.complete()
    session.start("Which is my earliest one?", "ui-turn-1-4")
    session.complete()
    assert rows[-1].proposed.intent == Intent.CLARIFY
    assert rows[-1].proposed.reference is None


def test_shadow_never_retains_prompts_or_arbitrary_client_ids():
    rows = []
    session = ShadowSession(rows.append)
    session.start("search public information about TEST-PROMPT", "TEST-CLIENT-SECRET")
    session.complete("TEST-CLIENT-SECRET")
    assert rows[0].turn_id == correlation_id("TEST-CLIENT-SECRET")
    assert "TEST-" not in repr(asdict(rows[0]))


def test_shadow_interpretation_and_sink_failures_are_contained(monkeypatch):
    def fail(*args):
        raise RuntimeError("isolated fixture")

    session = ShadowSession(fail)
    session.start("calendar", "ui-turn-1-1")
    session.mark(Intent.CALENDAR, presented=True)
    session.complete()
    assert session.foreground.turn_id == "ui-turn-1-1"

    monkeypatch.setattr(shared_interpretation, "interpret", fail)
    session.start("calendar", "ui-turn-1-2")
    session.complete()
    assert session.foreground is None
