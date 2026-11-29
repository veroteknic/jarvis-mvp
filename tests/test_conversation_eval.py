"""Small synthetic conversational evaluation suite.

These fixtures are newly written. No export message, identifier, or private
phrasing is used. The suite checks reply mechanics, not resemblance to any
real conversation.
"""
from __future__ import annotations

import re

import pytest


FORMAL_OPENERS = re.compile(r"^(certainly|sure thing|i'?d be happy|hello[,!]?|greetings)", re.I)
REFLEXIVE_ENDINGS = re.compile(r"\b(anything else|let me know if|hope this helps|is there anything)\b", re.I)
ACKNOWLEDGEMENT = re.compile(
    r"\b(that sounds|sorry|that'?s (rough|annoying|frustrating)|yeah,? that|i hear|sounds like)\b",
    re.I,
)
GENERIC_HUMAN_CLAIM = re.compile(r"\b(as an ai|as a human|i feel your pain|i know exactly how you feel)\b", re.I)


def words(text: str) -> int:
    return len(re.findall(r"\b[\w']+\b", text))


def evaluate_reply(reply: str, mode: str, prior_topic: str | None = None) -> list[str]:
    failures: list[str] = []
    low = reply.lower().strip()

    if mode == "short_reply" and words(reply) > 18:
        failures.append("too long for a short reply")
    if mode == "casual" and (words(reply) > 25 or FORMAL_OPENERS.search(reply)):
        failures.append("too formal or too long for casual chat")
    if mode == "humour":
        if reply.count("!") > 1 or reply.count("😂") > 1:
            failures.append("humour markers are forced")
        if words(reply) > 30 or "?" not in reply:
            failures.append("playful reply should stay short and keep the thread moving")
    if mode == "emotional":
        if not ACKNOWLEDGEMENT.search(reply):
            failures.append("missing brief acknowledgement")
        if GENERIC_HUMAN_CLAIM.search(reply):
            failures.append("fake human/emotional claim")
        if words(reply) > 60:
            failures.append("emotional reply is too verbose")
    if mode == "topic_continuity":
        if not prior_topic or prior_topic.lower() not in low:
            failures.append("prior topic not carried forward")
    if mode == "natural_ending" and (REFLEXIVE_ENDINGS.search(reply) or words(reply) > 35):
        failures.append("reflexive or padded ending")
    return failures


SYNTHETIC_CASES = [
    ("casual", "hey, what's up", None),
    ("humour", "impressive consistency. what did it do this time?", None),
    ("emotional", "that sounds rough. want to vent, or want a distraction?", None),
    ("topic_continuity", "back to the build — did the latest change fix it?", "build"),
    ("short_reply", "yep, that one", None),
    ("natural_ending", "done. it's running now.", None),
]


@pytest.mark.parametrize("mode,reply,prior_topic", SYNTHETIC_CASES)
def test_synthetic_reply_passes_expected_mechanics(mode, reply, prior_topic):
    assert evaluate_reply(reply, mode, prior_topic) == []


@pytest.mark.parametrize(
    "mode,reply,prior_topic,expected",
    [
        ("short_reply", "Certainly! I would be happy to help with that request and provide a detailed explanation of every step clearly.", None, "too long"),
        ("casual", "Hello! How may I assist you today?", None, "formal"),
        ("emotional", "As a human, I know exactly how you feel.", None, "fake human"),
        ("topic_continuity", "I cannot discuss that.", "build", "prior topic"),
        ("natural_ending", "Done. Anything else I can help with?", None, "ending"),
    ],
)
def test_eval_rejects_generic_failure_modes(mode, reply, prior_topic, expected):
    failures = evaluate_reply(reply, mode, prior_topic)
    assert failures
    assert any(expected in failure for failure in failures)


def test_active_prompt_encodes_eval_dimensions(client):
    import app

    prompt = app.build_system_prompt(
        name="C.A.R.L.A",
        persona=app.load_persona(),
        memories="(none)",
        utc="2026-01-01 00:00:00 UTC",
        device_name="Test",
        device_kind="web",
        device_id="dev1",
    )
    low = prompt.lower()
    for phrase in [
        "compact reply",
        "short user message",
        "one focused question",
        "acknowledge briefly",
        "light humour",
        "topic changes",
        "matter is resolved",
    ]:
        assert phrase in low
