import asyncio
from pathlib import Path
from unittest.mock import patch

from src.personality.tone_profile_store import ToneProfileStore
from src.skills.general_chat import GeneralChatSkill


def test_general_chat_depth_hint_detection():
    assert GeneralChatSkill._user_requested_depth("go deeper on this topic") is True
    assert GeneralChatSkill._user_requested_depth("give me the long version") is True
    assert GeneralChatSkill._user_requested_depth("quick summary please") is False


def test_general_chat_concise_enforcer_limits_length_and_sentences():
    long_text = (
        "First sentence has useful context. "
        "Second sentence adds details. "
        "Third sentence should be dropped. "
        "Fourth sentence should also be dropped."
    )
    out = GeneralChatSkill._enforce_concise_response(long_text, max_sentences=2, max_chars=120)
    assert "First sentence" in out
    assert "Second sentence" in out
    assert "Third sentence" not in out
    assert len(out) <= 120


def test_general_chat_detailed_tone_changes_prompt_and_preserves_more_context(tmp_path: Path):
    store = ToneProfileStore(tmp_path / "tone_profile.json")
    store.set_global_profile("detailed")
    skill = GeneralChatSkill(tone_store=store)
    captured = {}

    def _fake_generate_chat(_prompt: str, **kwargs):
        captured.update(kwargs)
        return (
            "First sentence has useful context. "
            "Second sentence adds details. "
            "Third sentence keeps important nuance. "
            "Fourth sentence rounds it out."
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(skill._run_local_model("What is a GPU?"))

    assert result is not None
    assert result.success is True
    assert "Third sentence keeps important nuance." in result.message
    assert "butler-like courtesy" not in captured["system_prompt"]
    assert "Tone profile: Detailed." in captured["system_prompt"]
    assert captured["max_tokens"] > 90
    assert (result.data or {}).get("tone_profile") == "detailed"


def test_general_chat_concise_tone_tightens_casual_chat_budget(tmp_path: Path):
    store = ToneProfileStore(tmp_path / "tone_profile.json")
    store.set_global_profile("concise")
    skill = GeneralChatSkill(tone_store=store)
    captured = {}

    def _fake_generate_chat(_prompt: str, **kwargs):
        captured.update(kwargs)
        return (
            "First sentence has useful context. "
            "Second sentence adds details. "
            "Third sentence keeps important nuance."
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(skill._run_local_model("What is a GPU?"))

    assert result is not None
    assert result.success is True
    assert "Second sentence adds details." not in result.message
    assert captured["max_tokens"] <= 200
    assert "Tone profile: Concise." in captured["system_prompt"]
    assert (result.data or {}).get("tone_profile") == "concise"


def test_general_chat_routes_greetings_through_llm_for_warm_response():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(_prompt: str, **kwargs):
        captured.update(kwargs)
        return "Hey! What are you working on today?"

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(skill.handle("hello", context=[], session_state={}))

    assert result is not None
    assert result.success is True
    # Greeting now goes through the LLM with personality, not a canned response
    assert "deterministic_social" not in (result.data or {}).get("structured_data", {})
    # Casual mode should use warmer temperature
    assert captured.get("temperature", 0) >= 0.4


def test_general_chat_uses_deterministic_local_thanks_without_model_call():
    skill = GeneralChatSkill()

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        result = asyncio.run(skill.handle("thanks", context=[], session_state={}))

    assert result is not None
    assert result.success is True
    assert result.message == "You're welcome."


def test_general_chat_builds_bounded_conversational_prompt_with_session_context():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return "It matters because GPUs accelerate the parallel work used in graphics and machine learning."

    context = [
        {"role": "user", "content": "What is a GPU?"},
        {"role": "assistant", "content": "A GPU is a processor designed for highly parallel work, especially graphics and machine learning."},
        {"role": "user", "content": "I mostly care about why it matters for local AI."},
        {"role": "assistant", "content": "It matters because local AI inference benefits from fast parallel math and enough memory bandwidth."},
    ]
    session_state = {
        "active_topic": "local AI hardware",
        "project_thread_active": "Nova runtime polish",
        "session_id": "sess-1",
        "conversation_context": {
            "topic": "local AI hardware",
            "user_goal": "Figure out why GPUs matter for local AI.",
            "open_question": "Why does that matter for local AI?",
            "active_options": ["Use a GPU", "Stay CPU-only"],
            "latest_recommendation": "Use a GPU if you care about practical local model speed.",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle("Why does that matter?", context=context, session_state=session_state)
        )

    assert result is not None
    assert result.success is True
    assert "Recent conversation" in captured["prompt"]
    assert "User: What is a GPU?" in captured["prompt"]
    assert "Nova: A GPU is a processor designed for highly parallel work" in captured["prompt"]
    assert "Current user message:\nWhy does that matter?" in captured["prompt"]
    assert "Active topic: local AI hardware" in captured["prompt"]
    assert "Active project thread: Nova runtime polish" in captured["prompt"]
    assert "Current thread goal: Figure out why GPUs matter for local AI." in captured["prompt"]
    assert "Active options: 1. Use a GPU | 2. Stay CPU-only" in captured["prompt"]
    assert "Latest recommendation: Use a GPU if you care about practical local model speed." in captured["prompt"]
    assert captured["session_id"] == "sess-1"


def test_general_chat_blocks_fetch_shaped_weather_but_allows_weather_discussion():
    skill = GeneralChatSkill()

    assert skill.can_handle("weather") is False
    assert skill.can_handle("what's the weather?") is False
    assert skill.can_handle("how should I think about today's weather?") is True


def test_general_chat_prompt_injects_sourced_brief_facts_for_followups():
    skill = GeneralChatSkill()
    prompt = skill._build_conversational_prompt(
        "Will it rain later?",
        context=[],
        session_state={
            "brief_weather": {
                "type": "weather",
                "data": {
                    "summary": "72 degrees F and Partially cloudy in Ann Arbor.",
                    "status": "ok",
                    "provider": "Visual Crossing",
                    "forecast": {"today": "87F/63F, Partially cloudy"},
                },
            },
            "active_brief_item": "weather",
        },
    )

    assert "Grounded brief facts for this follow-up" in prompt
    assert "Weather [source: Visual Crossing/weather widget; status: sourced]" in prompt
    assert "72 degrees F" in prompt
    assert "The loaded source does not say" in prompt
    assert "Inference:" in prompt


def test_general_chat_prompt_does_not_inject_brief_facts_for_unrelated_domain_prompts():
    skill = GeneralChatSkill()
    session_state = {
        "brief_weather": {
            "type": "weather",
            "data": {
                "summary": "72 degrees F and Partially cloudy in Ann Arbor.",
                "status": "ok",
                "provider": "Visual Crossing",
            },
        },
        "news_cache": [{"title": "Loaded headline", "source": "NPR"}],
        "brief_calendar": {
            "type": "calendar",
            "summary": "Two events today.",
            "events": [{"title": "Meeting", "date": "2026-07-11", "time": "2:00 PM"}],
        },
        "last_calendar_events": [{"title": "Meeting", "date": "2026-07-11", "time": "2:00 PM"}],
        "active_brief_item": "weather",
    }

    for query in (
        "Should I create a weather-themed product?",
        "Why does my news-themed advertisement look bad?",
        "What do you think of my calendar logo?",
    ):
        prompt = skill._build_conversational_prompt(query, context=[], session_state=session_state)
        assert "Grounded brief facts for this follow-up" not in prompt


def test_general_chat_emits_structured_conversation_context_for_option_thread():
    skill = GeneralChatSkill()

    def _fake_generate_chat(_prompt: str, **kwargs):
        return "Start with the minimal operator dashboard because it is the calmest and easiest to validate first."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one should we start with?"},
    ]
    session_state = {
        "session_id": "sess-context",
        "active_topic": "Nova dashboard",
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Which one should we start with?",
                context=context,
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    conversation_context = (result.data or {}).get("conversation_context") or {}
    assert conversation_context["topic"] == "Nova dashboard"
    assert conversation_context["open_question"] == "Which one should we start with?"
    assert conversation_context["last_answer_kind"] == "recommendation"
    assert conversation_context["active_options"] == [
        "Minimal operator dashboard",
        "Research-first workspace",
        "Ambient command center",
    ]
    assert "minimal operator dashboard" in conversation_context["latest_recommendation"].lower()
    assert conversation_context["last_options_snapshot"] == conversation_context["active_options"]


def test_general_chat_resets_stale_context_when_topic_clearly_changes():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "Start by keeping the weather page simple and readable."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one feels calm but useful?"},
        {"role": "assistant", "content": "The minimal operator dashboard is the calmest while still staying useful."},
    ]
    session_state = {
        "session_id": "sess-reset",
        "active_topic": "weather page redesign",
        "conversation_context": {
            "topic": "Nova dashboard",
            "user_goal": "Choose a calmer dashboard direction.",
            "open_question": "Which one feels calm but useful?",
            "active_options": [
                "Minimal operator dashboard",
                "Research-first workspace",
                "Ambient command center",
            ],
            "latest_recommendation": "The minimal operator dashboard is the calmest while still staying useful.",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "How should we redesign the weather page?",
                context=context,
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    assert "Active topic: weather page redesign" in captured["prompt"]
    assert "Current thread goal: Choose a calmer dashboard direction." not in captured["prompt"]
    assert "Active options:" not in captured["prompt"]
    conversation_context = (result.data or {}).get("conversation_context") or {}
    assert conversation_context["topic"] == "weather page redesign"
    assert conversation_context["user_goal"] == "How should we redesign the weather page?"
    assert conversation_context["active_options"] == []
    assert "dashboard" not in (conversation_context.get("latest_recommendation") or "").lower()


def test_general_chat_uses_detailed_presentation_preference_for_followup_depth_request():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return (
            "The bigger reason is that GPUs handle parallel math well. "
            "That matters because local AI workloads often batch many similar operations. "
            "It also matters because memory bandwidth and accelerator tooling affect practical speed."
        )

    context = [
        {"role": "user", "content": "Why do GPUs matter for local AI?"},
        {"role": "assistant", "content": "They matter because they speed up the parallel math used in local AI."},
    ]
    session_state = {
        "session_id": "sess-detailed",
        "active_topic": "local AI hardware",
        "conversation_context": {
            "topic": "local AI hardware",
            "user_goal": "Understand why GPUs matter for local AI.",
            "open_question": "Why do GPUs matter for local AI?",
            "last_answer_kind": "explanation",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go deeper on that.",
                context=context,
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    system_text = "\n".join(
        row["content"] for row in captured["messages"] if row.get("role") == "system"
    )
    assert "Presentation preference: Detailed." in system_text
    assert captured["max_tokens"] > 200
    conversation_context = (result.data or {}).get("conversation_context") or {}
    assert conversation_context["presentation_preference"] == "detailed"
    assert conversation_context["topic"] == "local AI hardware"


def test_general_chat_uses_technical_presentation_preference_for_rewrite_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return "A GPU matters because it accelerates matrix operations, parallel tensor workloads, and memory-bandwidth-heavy inference steps."

    context = [
        {"role": "user", "content": "Why do GPUs matter for local AI?"},
        {"role": "assistant", "content": "They matter because they speed up the parallel math used in local AI."},
    ]
    session_state = {
        "session_id": "sess-technical",
        "active_topic": "local AI hardware",
        "conversation_context": {
            "topic": "local AI hardware",
            "user_goal": "Understand why GPUs matter for local AI.",
            "open_question": "Why do GPUs matter for local AI?",
            "rewrite_target": "They matter because they speed up the parallel math used in local AI.",
            "last_answer_kind": "explanation",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Give me the technical version.",
                context=context,
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    system_text = "\n".join(
        row["content"] for row in captured["messages"] if row.get("role") == "system"
    )
    assert "Presentation preference: Technical." in system_text
    assert "Current thread goal: Understand why GPUs matter for local AI." in captured["prompt"]
    conversation_context = (result.data or {}).get("conversation_context") or {}
    assert conversation_context["presentation_preference"] == "technical"


def test_general_chat_adds_natural_followup_prompt_for_exploratory_queries():
    skill = GeneralChatSkill()

    def _fake_generate_chat(_prompt: str, **kwargs):
        return "A good starting point is a simple dashboard with a few high-signal panels."

    session_state = {
        "turn_count": 0,
        "last_clarification_turn": None,
        "deep_mode_armed": False,
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Can we brainstorm options and compare trade-offs for Nova's dashboard layout?",
                context=[],
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    assert "simple dashboard with a few high-signal panels." in result.message
    assert "compare two or three directions or go deeper on one path" in result.message


def test_general_chat_uses_nova_mode_guidance_for_brainstorming_prompt():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(_prompt: str, **kwargs):
        captured.update(kwargs)
        return "Here are a few ideas. One is calmer. One is denser."

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(skill._run_local_model("Brainstorm three dashboard directions."))

    assert result is not None
    assert result.success is True
    assert captured["messages"][-1] == {
        "role": "user",
        "content": "Brainstorm three dashboard directions.",
    }
    guidance = [
        message["content"]
        for message in captured["messages"][:-1]
        if message["role"] == "system"
    ]
    assert any(
        "Communication style: Exploratory and grounded." in content
        and "Keep the options easy to compare." in content
        for content in guidance
    )
    assert result.message.startswith("Here are a few grounded directions.")


def test_general_chat_uses_nova_wording_for_analytical_answers():
    skill = GeneralChatSkill()

    def _fake_generate_chat(_prompt: str, **kwargs):
        return "I think the first trade-off matters most because it keeps the interface calmer."

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(skill._run_local_model("Analyze the trade-offs in this dashboard design."))

    assert result is not None
    assert result.success is True
    assert result.message == "The clearest read is that the first trade-off matters most because it keeps the interface calmer."


def test_general_chat_adds_reference_hint_for_ordinal_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "The first option is the best starting point because it is simpler to validate."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "Here are three ideas:\n1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with the first.",
                context=context,
                session_state={"session_id": "sess-ordinal"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option 1: Minimal operator dashboard" in captured["prompt"]
    assert "Current user message:\nGo with the first." in captured["prompt"]


def test_general_chat_adds_semantic_reference_hint_for_descriptor_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "The minimal operator dashboard is still the best fit."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "Here are three ideas:\n1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one would feel calm but still useful?"},
        {
            "role": "assistant",
            "content": "The minimal operator dashboard is the calmest while still staying useful.",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with the calmer option.",
                context=context,
                session_state={"session_id": "sess-semantic"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option 1: Minimal operator dashboard" in captured["prompt"]


def test_general_chat_adds_semantic_reference_hint_for_that_one_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "Then we should continue with the minimal operator dashboard."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "Here are three ideas:\n1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one would feel calm but still useful?"},
        {
            "role": "assistant",
            "content": "The minimal operator dashboard is the calmest while still staying useful.",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with that one.",
                context=context,
                session_state={"session_id": "sess-that-one"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option 1: Minimal operator dashboard" in captured["prompt"]


def test_general_chat_adds_semantic_reference_hint_for_modifier_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "Then we should keep the minimal operator dashboard as the direction."

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one would feel calm but still useful?"},
        {
            "role": "assistant",
            "content": "The minimal operator dashboard is the calmest while still staying useful.",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with the calmer one, but simpler.",
                context=context,
                session_state={"session_id": "sess-modifier"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option 1: Minimal operator dashboard" in captured["prompt"]


def test_general_chat_uses_structured_recommendation_context_for_that_approach_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "That approach still points to the minimal operator dashboard."

    session_state = {
        "session_id": "sess-approach",
        "active_topic": "Nova dashboard",
        "conversation_context": {
            "topic": "Nova dashboard",
            "user_goal": "Choose a calmer dashboard direction.",
            "active_options": [
                "Minimal operator dashboard",
                "Research-first workspace",
                "Ambient command center",
            ],
            "latest_recommendation": "The minimal operator dashboard is the safest and calmest option to start with.",
            "last_answer_kind": "recommendation",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Let's go with that approach.",
                context=[],
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option 1: Minimal operator dashboard" in captured["prompt"]


def test_general_chat_does_not_guess_semantic_modifier_without_clean_anchor():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "I need a little more context before I can compare those options."

    context = [
        {"role": "user", "content": "We should compare some ideas."},
        {"role": "assistant", "content": "We could take a few different directions."},
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with the safer one.",
                context=context,
                session_state={"session_id": "sess-no-anchor"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "Likely referenced prior option" not in captured["prompt"]


def test_general_chat_asks_short_clarification_for_weak_semantic_anchor_with_options():
    skill = GeneralChatSkill()

    context = [
        {"role": "user", "content": "Give me three dashboard ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        result = asyncio.run(
            skill.handle(
                "Go with the safer one.",
                context=context,
                session_state={"session_id": "sess-clarify-options"},
            )
        )

    assert result is not None
    assert result.success is True
    assert result.message == (
        "Gotcha. Do you mean 1. Minimal operator dashboard, 2. Research-first workspace, "
        "or 3. Ambient command center?"
    )
    assert (result.data or {}).get("structured_data", {}).get("clarification_requested") is True


def test_general_chat_asks_rewrite_clarification_when_no_target_exists():
    skill = GeneralChatSkill()

    session_state = {
        "session_id": "sess-rewrite-clarify",
        "conversation_context": {
            "topic": "Nova dashboard",
            "user_goal": "Choose a calmer dashboard direction.",
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        result = asyncio.run(
            skill.handle(
                "Make it simpler.",
                context=[],
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    assert result.message == "Sure thing. Do you want a simpler rewrite of my last answer or a different approach?"
    assert (result.data or {}).get("structured_data", {}).get("clarification_requested") is True


def test_general_chat_falls_back_normally_when_no_meaningful_anchor_exists():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "I need more context to compare options here."

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Go with the safer one.",
                context=[],
                session_state={"session_id": "sess-no-meaningful-anchor"},
            )
        )

    assert result is not None
    assert result.success is True
    assert captured["prompt"] == "Go with the safer one."


def test_general_chat_adds_rewrite_hint_for_clarify_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "I mean that GPUs matter because they speed up the parallel math used in local AI."

    context = [
        {"role": "user", "content": "Why do GPUs matter for local AI?"},
        {
            "role": "assistant",
            "content": "They matter because local AI inference benefits from fast parallel math and enough memory bandwidth.\n\nIf you want, I can go deeper on one part.",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "What do you mean by that?",
                context=context,
                session_state={"session_id": "sess-clarify"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "User wants you to clarify the last assistant answer." in captured["prompt"]
    assert "Target prior answer: They matter because local AI inference benefits from fast parallel math and enough memory bandwidth." in captured["prompt"]
    assert "If you want, I can go deeper on one part." not in captured["prompt"]


def test_general_chat_adds_rewrite_hint_for_simpler_followup():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "Put simply, GPUs help because they do lots of math at once."

    context = [
        {"role": "user", "content": "Why do GPUs matter for local AI?"},
        {
            "role": "assistant",
            "content": "They matter because local AI inference benefits from fast parallel math and enough memory bandwidth.",
        },
    ]

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "Say that simpler.",
                context=context,
                session_state={"session_id": "sess-simpler"},
            )
        )

    assert result is not None
    assert result.success is True
    assert "User wants you to restate the last assistant answer in simpler language." in captured["prompt"]


def test_general_chat_rolls_older_context_into_summary():
    skill = GeneralChatSkill()
    session_state = {"active_topic": "Nova dashboard", "general_chat_summary": {}}
    context = [
        {"role": "user", "content": "I want to redesign Nova's dashboard for daily use."},
        {"role": "assistant", "content": "We can focus on clarity first."},
        {"role": "user", "content": "Give me three layout ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one would feel calm but still useful?"},
        {"role": "assistant", "content": "The minimal operator dashboard is the calmest."},
        {"role": "user", "content": "What should we prototype first?"},
        {"role": "assistant", "content": "Start with the minimal operator dashboard."},
        {"role": "user", "content": "Keep going."},
        {"role": "assistant", "content": "We should keep the first version narrow."},
        {"role": "user", "content": "What else matters?"},
        {"role": "assistant", "content": "Visual hierarchy and scannability."},
        {"role": "user", "content": "Continue."},
        {"role": "assistant", "content": "Then refine the trust surfaces."},
    ]

    retained = skill.roll_context_forward(context, session_state)

    assert len(retained) == skill._SUMMARY_RETAIN_CONTEXT_ENTRIES
    summary = session_state["general_chat_summary"]
    assert summary["topic"] == "Nova dashboard"
    assert "redesign nova's dashboard" in summary["user_goal"].lower()
    assert "what should we prototype first?" in summary["open_question"].lower()
    assert summary["relevant_options"][0] == "Minimal operator dashboard"


def test_general_chat_uses_summary_when_older_context_rolls_out():
    skill = GeneralChatSkill()
    captured = {}

    def _fake_generate_chat(prompt: str, **kwargs):
        captured["prompt"] = prompt
        return "Start with the minimal operator dashboard and refine it in small passes."

    context = [
        {"role": "user", "content": "I want to redesign Nova's dashboard for daily use."},
        {"role": "assistant", "content": "We can focus on clarity first."},
        {"role": "user", "content": "Give me three layout ideas."},
        {
            "role": "assistant",
            "content": "1. Minimal operator dashboard\n2. Research-first workspace\n3. Ambient command center",
        },
        {"role": "user", "content": "Which one would feel calm but still useful?"},
        {"role": "assistant", "content": "The minimal operator dashboard is the calmest."},
        {"role": "user", "content": "What should we prototype first?"},
        {"role": "assistant", "content": "Start with the minimal operator dashboard."},
        {"role": "user", "content": "Keep going."},
        {"role": "assistant", "content": "We should keep the first version narrow."},
    ]
    session_state = {
        "session_id": "sess-summary",
        "active_topic": "Nova dashboard",
        "general_chat_summary": {
            "topic": "Nova dashboard",
            "user_goal": "I want to redesign Nova's dashboard for daily use.",
            "open_question": "What should we prototype first?",
            "relevant_options": ["Minimal operator dashboard", "Research-first workspace"],
        },
    }

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        result = asyncio.run(
            skill.handle(
                "What should we build first now?",
                context=context,
                session_state=session_state,
            )
        )

    assert result is not None
    assert result.success is True
    assert "Earlier conversation summary" in captured["prompt"]
    assert "- Topic: Nova dashboard" in captured["prompt"]
    assert "- User goal: I want to redesign Nova's dashboard for daily use." in captured["prompt"]
    assert "Earlier options still relevant" in captured["prompt"]


def test_summary_goal_tracks_topic_without_mutating_saved_history():
    skill = GeneralChatSkill()
    old = "Explain how ocean tides work in winter."
    goal = "The train departure is Friday at noon."
    history = [{"role": "user", "content": text} for text in [old, goal] + ["Continue."] * 6]
    state = {"active_topic": "train departure"}
    prompt = skill._build_conversational_prompt("When is it?", context=history, session_state=state)
    assert old not in prompt
    assert f"User goal: {goal}" in prompt

    saved = {"topic": "ocean tides", "user_goal": old}
    state["general_chat_summary"] = saved
    prompt = skill._build_conversational_prompt("When is it?", session_state=state)
    assert old not in prompt
    state["active_topic"] = "ocean tides"
    assert old in skill._build_conversational_prompt("Back to ocean tides", session_state=state)
    assert saved["user_goal"] == old
    state["active_topic"] = "train departure in summer"
    assert old not in skill._build_conversational_prompt("When is it?", session_state=state)


def test_summary_goal_correction_and_budget():
    skill = GeneralChatSkill()
    state = {"active_topic": "train departure"}
    history = [{"role": "user", "content": text} for text in (
        "The train departure is Friday at noon.",
        "Correction: the train departure is Monday." + " extra" * 60,
    )]
    summary = skill._build_summary_snapshot(history, session_state=state)
    assert "Monday" in summary["user_goal"]
    assert len(summary["user_goal"]) <= skill._SUMMARY_MAX_FIELD_CHARS
    assert not skill._build_summary_snapshot([]).get("user_goal")



def test_saved_topic_preserves_implicit_goal_without_relabeling_details():
    saved = {"topic": "Project Atlas", "user_goal": "I want it ready by Friday.",
             "open_question": "Which route?", "relevant_options": ["North", "South"]}
    build = GeneralChatSkill._build_summary_snapshot
    assert build([], session_state={"active_topic": "Project Atlas"}, existing=saved) == saved
    switched = build([], session_state={"active_topic": "Project Birch"}, existing=saved)
    assert switched == {"topic": "Project Birch", "previous_goal": {
        "topic": "Project Atlas", "user_goal": saved["user_goal"],
    }}
    prompt = GeneralChatSkill()._build_conversational_prompt(
        "What is the status?", session_state={"active_topic": "Project Birch", "general_chat_summary": saved}
    )
    assert "Which route?" not in prompt and "North" not in prompt and "Friday" not in prompt
