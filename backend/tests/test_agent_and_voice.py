"""Phase 3 tests: Strands agent tools, deterministic headline/script guards, fallback, Polly/S3."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Any

import pytest

from kohracall import agent, cascade, fog, store, voice
from kohracall.catalog import get_scenario
from kohracall.models import BriefingRequest, Step

TOOL_ORDER = [
    "get_schedule",
    "get_corridor_fog",
    "get_upstream_reports",
    "compute_cascade",
    "assess_connection",
]


def _scenario_request_dict(scenario_id: str) -> dict[str, Any]:
    scenario = get_scenario(scenario_id)
    return {
        "mode": "scenario",
        "scenarioId": scenario.id,
        "legs": [leg.model_dump(by_alias=True) for leg in scenario.legs],
        "pickup": {"travelMinutes": scenario.default_pickup_minutes},
    }


class FakeAgentResult:
    def __init__(self, structured_output: Any = None) -> None:
        self.structured_output = structured_output


def _narrative(headline: str | None = None) -> agent.BriefingNarrative:
    return agent.BriefingNarrative(
        headline=headline
        if headline is not None
        else "Hold pickup: 12417 reaches New Delhi at 09:15; connection 12011 risk is HIGH.",
        script_en=(
            "KohraCall Red alert. Train 12417 arrives New Delhi at 09:15, 135 minutes "
            "late. Leave home at 08:35, not 06:20. Connection 12011 risk is HIGH."
        ),
        script_hi=(
            "कोहरा-कॉल रेड अलर्ट: ट्रेन 12417 नई दिल्ली 07:00 से 09:15 बजे पहुंचेगी, "
            "135 मिनट देरी। पिकअप के लिए घर से 08:35 बजे निकलें।"
        ),
    )


@pytest.fixture
def captured_steps(monkeypatch: pytest.MonkeyPatch) -> list[Step]:
    steps: list[Step] = []
    monkeypatch.setattr(store, "append_step", lambda briefing_id, step: steps.append(step))
    return steps


@pytest.fixture
def model_spy(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    created: list[Any] = []

    class FakeBedrockModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            created.append(self)

    monkeypatch.setattr(agent, "BedrockModel", FakeBedrockModel)
    return created


def _install_fake_agent(monkeypatch: pytest.MonkeyPatch, on_call: Any) -> list[Any]:
    created: list[Any] = []

    class FakeAgent:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.tools = {item.tool_name: item for item in kwargs.get("tools", [])}
            created.append(self)

        def __call__(
            self, prompt: str, *, structured_output_model: Any = None, **kwargs: Any
        ) -> FakeAgentResult:
            return on_call(self, prompt, structured_output_model)

    monkeypatch.setattr(agent, "Agent", FakeAgent)
    return created


def _call_all_tools(fake_agent: Any) -> dict[str, str]:
    return {name: fake_agent.tools[name]() for name in TOOL_ORDER}


# ---------------------------------------------------------------------------
# Tools + happy path
# ---------------------------------------------------------------------------


def test_tools_log_steps_and_return_deterministic_numbers(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    monkeypatch.delenv("MODEL_ID", raising=False)
    tool_outputs: dict[str, str] = {}

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        assert structured_output_model is agent.BriefingNarrative
        assert "kanpur-fog-night" in prompt
        tool_outputs.update(_call_all_tools(fake_agent))
        return FakeAgentResult(_narrative())

    fake_agents = _install_fake_agent(monkeypatch, on_call)
    request = _scenario_request_dict("kanpur-fog-night")

    outcome = agent.run_briefing("b1", request)

    # Agent / model configuration
    assert model_spy[0].kwargs == {
        "model_id": "us.amazon.nova-pro-v1:0",
        "temperature": 0.2,
    }
    agent_cfg = fake_agents[0].kwargs
    assert agent_cfg["callback_handler"] is None
    assert "Never invent or alter" in agent_cfg["system_prompt"]
    assert len(agent_cfg["tools"]) == 5

    # Five tools -> five live timeline steps with exact titles and sources
    assert outcome["steps"] == 5
    assert outcome["fallback"] is False
    assert [step.n for step in captured_steps] == [1, 2, 3, 4, 5]
    assert [step.kind for step in captured_steps] == ["tool"] * 5
    assert [step.title for step in captured_steps] == [
        "get_schedule 12417 & 12011",
        "get_corridor_fog prayagraj-kanpur-delhi",
        "get_upstream_reports 12417",
        "compute_cascade 12417 PRYJ->NDLS",
        "assess_connection NDLS -> 12011",
    ]
    assert [step.source for step in captured_steps] == [
        "schedule",
        "scenario",
        "scenario",
        "schedule",
        "schedule",
    ]
    for step in captured_steps:
        assert isinstance(step.ms, int) and step.ms >= 0
        assert datetime.fromisoformat(step.at).utcoffset().total_seconds() == 5.5 * 3600

    schedule_detail = captured_steps[0].detail
    assert schedule_detail.startswith(
        "Loaded 12417 Prayagraj Express (PRYJ 22:10 -> NDLS 07:00) and onward 12011 "
    )
    assert "NDLS 07:40 -> CDG 10:59" in schedule_detail

    fog_detail = captured_steps[1].detail
    assert fog_detail.startswith(
        "Simulated scenario fog (kanpur-fog-night) — Dense fog pocket:"
    )
    assert "CNB 40m" in fog_detail and "ETW 45m" in fog_detail
    assert "NDLS 420m" in fog_detail

    reports_detail = captured_steps[2].detail
    assert "Simulated demo report: 12417 at CNB +68m" in reports_detail
    assert "12451 at ETW +54m" in reports_detail

    cascade_detail = captured_steps[3].detail
    assert "upstream +68m at CNB" in cascade_detail
    assert "+76m fog penalty" in cascade_detail
    assert "-9m slack recovery" in cascade_detail
    assert "+135m total" in cascade_detail
    assert "(07:00 -> 09:15)" in cascade_detail

    assert captured_steps[4].detail == (
        "12417 predicted at NDLS 09:15 vs 12011 departure 07:40 "
        "(-115m buffer after 20m transfer) => HIGH risk."
    )

    # Tool JSON payloads exposed to the LLM
    schedule_payload = json.loads(tool_outputs["get_schedule"])
    assert [leg["trainNo"] for leg in schedule_payload["legs"]] == ["12417", "12011"]
    assert schedule_payload["legs"][0]["scheduledDeparture"] == "2026-12-18T22:10:00+05:30"
    assert schedule_payload["legs"][0]["scheduledArrival"] == "2026-12-19T07:00:00+05:30"

    fog_payload = json.loads(tool_outputs["get_corridor_fog"])
    assert fog_payload["corridorId"] == "prayagraj-kanpur-delhi"
    assert fog_payload["simulated"] is True
    assert fog_payload["visibilityM"]["CNB"] == 40.0
    assert fog_payload["visibilityM"]["CDG"] == 900.0

    reports_payload = json.loads(tool_outputs["get_upstream_reports"])
    assert reports_payload["simulated"] is True
    assert reports_payload["reports"][0]["trainNo"] == "12417"
    assert reports_payload["reports"][0]["reportedDelayMin"] == 68

    cascade_payload = json.loads(tool_outputs["compute_cascade"])
    assert cascade_payload["primary"]["totalDelayMinutes"] == 135
    assert cascade_payload["primary"]["predictedArrival"] == "2026-12-19T09:15:00+05:30"
    assert cascade_payload["primary"]["worstVisibilityStation"] == "CNB"
    assert cascade_payload["verdict"]["level"] == "RED"
    assert cascade_payload["secondLeg"]["trainNo"] == "12011"

    connection_payload = json.loads(tool_outputs["assess_connection"])
    assert connection_payload["connection"] == {
        "trainNo": "12011",
        "bufferMinutes": -115,
        "risk": "HIGH",
    }
    assert connection_payload["predictedArrivalTime"] == "09:15"
    assert connection_payload["nextDepartureTime"] == "07:40"

    # Final verdict is recomputed deterministically; LLM headline kept only because it quotes 09:15
    verdict = outcome["verdict"]
    deterministic = cascade.evaluate_trip(BriefingRequest.model_validate(request)).verdict
    assert verdict.model_dump(exclude={"headline"}) == deterministic.model_dump(
        exclude={"headline"}
    )
    assert verdict.level == "RED"
    assert verdict.delay_minutes == 135
    assert verdict.connection is not None and verdict.connection.buffer_minutes == -115
    assert "08:35" in verdict.pickup_advice and "06:20" in verdict.pickup_advice
    assert verdict.headline == _narrative().headline
    assert outcome["script"].en == _narrative().script_en
    assert outcome["script"].hi == _narrative().script_hi
    assert len(outcome["script"].en.split()) <= 70
    assert len(outcome["script"].hi.split()) <= 70


def test_headline_kept_only_when_exact_predicted_hhmm_present(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    bad_headline = "Fog will delay 12417; check before leaving."  # no 09:15

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        _call_all_tools(fake_agent)
        return FakeAgentResult(_narrative(headline=bad_headline))

    _install_fake_agent(monkeypatch, on_call)
    request = _scenario_request_dict("kanpur-fog-night")
    outcome = agent.run_briefing("b1", request)

    deterministic = cascade.evaluate_trip(BriefingRequest.model_validate(request)).verdict
    assert outcome["verdict"].headline == deterministic.headline
    assert "09:15" in outcome["verdict"].headline
    assert outcome["verdict"].headline != bad_headline
    assert outcome["steps"] == 5


def test_wrong_llm_numbers_or_non_devanagari_fall_back_to_templates(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    bad_narrative = agent.BriefingNarrative(
        headline="Hold pickup: 12417 now arrives New Delhi at 09:15.",
        script_en=(
            "Train 12417 arrives at 10:45 after 999 minutes delay; leave home at 11:00."
        ),
        script_hi="KohraCall red alert: 12417 arrives 09:15, 135 minutes late, leave 08:35.",
    )

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        _call_all_tools(fake_agent)
        return FakeAgentResult(bad_narrative)

    _install_fake_agent(monkeypatch, on_call)
    request = BriefingRequest.model_validate(_scenario_request_dict("kanpur-fog-night"))
    outcome = agent.run_briefing("b1", request)

    evaluation = cascade.evaluate_trip(request)
    expected_en = agent._fallback_script_en(evaluation, request)
    expected_hi = agent._fallback_script_hi(evaluation, request)

    assert outcome["verdict"].headline == bad_narrative.headline  # contains exact 09:15
    assert outcome["script"].en == expected_en
    assert outcome["script"].hi == expected_hi
    assert "09:15" in outcome["script"].en and "135" in outcome["script"].en
    assert "08:35" in outcome["script"].en and "08:35" in outcome["script"].hi
    assert agent.DEVANAGARI_RE.search(outcome["script"].hi)
    assert "999" not in outcome["script"].en
    assert "10:45" not in outcome["script"].en
    assert len(outcome["script"].en.split()) <= 70
    assert len(outcome["script"].hi.split()) <= 70


def test_script_over_70_words_is_trimmed(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    long_en = (
        "KohraCall Red alert. Train 12417 arrives New Delhi at 09:15, 135 minutes late. "
        "Leave home at 08:35, not 06:20. "
        + " ".join(["Extra filler words"] * 40)
    )
    long_narrative = agent.BriefingNarrative(
        headline="Hold pickup: 12417 reaches New Delhi at 09:15.",
        script_en=long_en,
        script_hi=(
            "कोहरा-कॉल रेड अलर्ट: ट्रेन 12417 नई दिल्ली 07:00 से 09:15 बजे पहुंचेगी, "
            "135 मिनट देरी। पिकअप के लिए घर से 08:35 बजे निकलें। "
            + " ".join(["अतिरिक्त शब्द"] * 40)
        ),
    )

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        return FakeAgentResult(long_narrative)

    _install_fake_agent(monkeypatch, on_call)
    outcome = agent.run_briefing(
        "b1", _scenario_request_dict("kanpur-fog-night")
    )
    assert len(outcome["script"].en.split()) == 70
    assert len(outcome["script"].hi.split()) == 70
    assert "09:15" in outcome["script"].en
    assert "09:15" in outcome["script"].hi


def test_single_leg_trip_uses_single_leg_connection_step(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        _call_all_tools(fake_agent)
        return FakeAgentResult(None)  # no structured narrative -> deterministic fallback

    _install_fake_agent(monkeypatch, on_call)
    request = BriefingRequest.model_validate(_scenario_request_dict("shiv-ganga-amber"))
    outcome = agent.run_briefing("b1", request)

    assert [step.title for step in captured_steps[:4]] == [
        "get_schedule 12559",
        "get_corridor_fog prayagraj-kanpur-delhi",
        "get_upstream_reports 12559",
        "compute_cascade 12559 BNRS->NDLS",
    ]
    assert captured_steps[4].title == "assess_connection 12559 single-leg"
    assert "no onward connection" in captured_steps[4].detail

    last_step = captured_steps[-1]
    assert last_step.kind == "reasoning"
    assert last_step.title == "Fallback: deterministic cascade briefing"
    assert "no structured narrative" in last_step.detail
    assert len(captured_steps) == 6
    assert outcome["steps"] == 6

    evaluation = cascade.evaluate_trip(request)
    assert outcome["verdict"].level == "AMBER"
    assert outcome["verdict"].connection is None
    assert outcome["script"].en == agent._fallback_script_en(evaluation, request)
    assert outcome["script"].hi == agent._fallback_script_hi(evaluation, request)


# ---------------------------------------------------------------------------
# Bedrock fallback + timeout
# ---------------------------------------------------------------------------


def test_bedrock_exception_after_tool_steps_logs_fallback_reasoning(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        fake_agent.tools["get_schedule"]()
        fake_agent.tools["get_corridor_fog"]()
        raise RuntimeError("ThrottlingException: Too many requests")

    _install_fake_agent(monkeypatch, on_call)
    request = BriefingRequest.model_validate(_scenario_request_dict("kanpur-fog-night"))
    outcome = agent.run_briefing("b1", request)

    assert len(captured_steps) == 3
    assert [step.n for step in captured_steps] == [1, 2, 3]
    assert [step.kind for step in captured_steps] == ["tool", "tool", "reasoning"]
    fallback_step = captured_steps[-1]
    assert fallback_step.title == "Fallback: deterministic cascade briefing"
    assert "Bedrock unavailable" in fallback_step.detail
    assert "ThrottlingException" in fallback_step.detail
    assert fallback_step.source == "schedule"
    assert outcome["steps"] == 3
    assert outcome["fallback"] is True

    evaluation = cascade.evaluate_trip(request)
    assert outcome["verdict"].model_dump() == evaluation.verdict.model_dump()
    assert outcome["script"].en == agent._fallback_script_en(evaluation, request)
    assert outcome["script"].hi == agent._fallback_script_hi(evaluation, request)
    assert "simulated" in outcome["script"].en.lower()
    assert "सिम्युलेटेड" in outcome["script"].hi
    assert len(outcome["script"].en.split()) <= 70
    assert len(outcome["script"].hi.split()) <= 70


def test_bedrock_timeout_triggers_deterministic_fallback(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    release = threading.Event()

    class SlowAgent:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def __call__(self, prompt: str, **kwargs: Any) -> FakeAgentResult:
            release.wait(timeout=2.0)
            return FakeAgentResult(_narrative())

    monkeypatch.setattr(agent, "Agent", SlowAgent)
    monkeypatch.setattr(agent, "AGENT_TIMEOUT_SECONDS", 0.05)
    request = BriefingRequest.model_validate(_scenario_request_dict("kanpur-fog-night"))
    try:
        outcome = agent.run_briefing("b1", request)
    finally:
        release.set()

    assert len(captured_steps) == 1
    assert captured_steps[0].kind == "reasoning"
    assert "Bedrock unavailable" in captured_steps[0].detail
    assert "timed out" in captured_steps[0].detail
    assert outcome["steps"] == 1
    assert outcome["fallback"] is True
    assert outcome["verdict"].level == "RED"
    assert outcome["verdict"].delay_minutes == 135
    assert "09:15" in outcome["script"].en
    assert "09:15" in outcome["script"].hi


def test_model_id_env_override(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    monkeypatch.setenv("MODEL_ID", "us.amazon.nova-lite-v1:0")

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        return FakeAgentResult(_narrative())

    _install_fake_agent(monkeypatch, on_call)
    agent.run_briefing("b1", _scenario_request_dict("kanpur-fog-night"))
    assert model_spy[0].kwargs["model_id"] == "us.amazon.nova-lite-v1:0"
    assert model_spy[0].kwargs["temperature"] == 0.2


def test_custom_trip_without_scenario_uses_open_meteo_source_and_live_fog(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    request_dict = {
        "mode": "custom",
        "legs": [{"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"}],
        "pickup": {"travelMinutes": 35},
    }
    request = BriefingRequest.model_validate(request_dict)
    codes = fog.stations_for_legs(request.legs)
    monkeypatch.setattr(
        fog, "visibility_for_request", lambda req: {code: 1500.0 for code in codes}
    )

    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        _call_all_tools(fake_agent)
        narrative = agent.BriefingNarrative(
            headline="Corridor clear for 12451; reaches New Delhi around 05:55.",
            script_en=(
                "KohraCall Green clear. Train 12451 is expected at New Delhi around "
                "05:55. Leave home around 05:20 for the 35 minute drive."
            ),
            script_hi=(
                "कोहरा-कॉल ग्रीन क्लियर: ट्रेन 12451 नई दिल्ली लगभग 05:55 बजे पहुंचेगी। "
                "पिकअप के लिए घर से लगभग 05:20 बजे निकलें।"
            ),
        )
        return FakeAgentResult(narrative)

    _install_fake_agent(monkeypatch, on_call)
    outcome = agent.run_briefing("b1", request)

    assert captured_steps[1].source == "open-meteo"
    assert captured_steps[1].detail.startswith("Corridor clear; lowest visibility")
    assert captured_steps[2].source is None
    assert "No live upstream delay reports available" in captured_steps[2].detail
    assert outcome["verdict"].level == "GREEN"
    assert outcome["script"].en == (
        "KohraCall Green clear. Train 12451 is expected at New Delhi around "
        "05:55. Leave home around 05:20 for the 35 minute drive."
    )
    assert "simulated" not in outcome["script"].en.lower()
    # GREEN Hindi always uses the deterministic template (clean grammar + exact numbers).
    evaluation = cascade.evaluate_trip(request, fog_by_station={c: 1500.0 for c in codes})
    assert outcome["script"].hi == agent._fallback_script_hi(evaluation, request)
    assert "अनुसूचित" not in outcome["script"].hi
    for code, meters in zip(codes, [1500.0] * len(codes)):
        assert f"{code} {round(meters)}m" in captured_steps[1].detail


# ---------------------------------------------------------------------------
# Deterministic fallback templates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "scenario_id",
    ["kanpur-fog-night", "rajdhani-corridor-fog", "shiv-ganga-amber"],
)
def test_fallback_scripts_all_scenarios_are_bounded_and_labelled(scenario_id: str) -> None:
    scenario = get_scenario(scenario_id)
    request = BriefingRequest(
        mode="scenario",
        scenario_id=scenario.id,
        legs=scenario.legs,
        pickup={"travelMinutes": scenario.default_pickup_minutes},
    )
    evaluation = cascade.evaluate_trip(request)
    script_en = agent._fallback_script_en(evaluation, request)
    script_hi = agent._fallback_script_hi(evaluation, request)

    assert len(script_en.split()) <= 70
    assert len(script_hi.split()) <= 70
    assert agent.DEVANAGARI_RE.search(script_hi)
    predicted_hm = agent._fmt_hm(evaluation.verdict.predicted_arrival)
    assert predicted_hm in script_en
    assert predicted_hm in script_hi
    if evaluation.verdict.delay_minutes > 0:
        assert str(evaluation.verdict.delay_minutes) in script_en
        assert str(evaluation.verdict.delay_minutes) in script_hi
    pred_leave_hm, _ = agent._pickup_leave_hm(evaluation.verdict, request)
    assert pred_leave_hm in script_en
    assert pred_leave_hm in script_hi
    assert "simulated" in script_en.lower()
    assert "सिम्युलेटेड" in script_hi


def test_fallback_scripts_for_green_custom_trip_are_clear_and_unlabelled() -> None:
    request = BriefingRequest.model_validate(
        {
            "mode": "custom",
            "legs": [{"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"}],
            "pickup": {"travelMinutes": 40},
        }
    )
    clear_fog = {code: 2500.0 for code in fog.stations_for_legs(request.legs)}
    evaluation = cascade.evaluate_trip(request, fog_by_station=clear_fog, reports=[])
    assert evaluation.verdict.level == "GREEN"

    script_en = agent._fallback_script_en(evaluation, request)
    script_hi = agent._fallback_script_hi(evaluation, request)
    assert "Green clear" in script_en
    assert "on time" in script_en
    assert "simulated" not in script_en.lower()
    assert "ग्रीन क्लियर" in script_hi
    predicted_hm = agent._fmt_hm(evaluation.verdict.predicted_arrival)
    assert predicted_hm in script_en and predicted_hm in script_hi
    pred_leave_hm, _ = agent._pickup_leave_hm(evaluation.verdict, request)
    assert pred_leave_hm in script_en and pred_leave_hm in script_hi
    assert len(script_en.split()) <= 70
    assert len(script_hi.split()) <= 70


def test_limit_words_truncates_to_exact_limit() -> None:
    text = " ".join(f"word{i}" for i in range(90))
    limited = agent._limit_words(text, 70)
    assert len(limited.split()) == 70
    assert limited.endswith(".")
    assert agent._limit_words("short text", 70) == "short text"


# ---------------------------------------------------------------------------
# Voice: Polly Kajal neural + S3 upload + presigned URLs
# ---------------------------------------------------------------------------


class FakeAudioStream:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload


class FakePolly:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def synthesize_speech(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        body = f"MP3:{kwargs['LanguageCode']}:{kwargs['Text']}".encode()
        return {"AudioStream": FakeAudioStream(body)}


class FakeS3:
    def __init__(self) -> None:
        self.put_calls: list[dict[str, Any]] = []
        self.presign_calls: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> None:
        self.put_calls.append(kwargs)

    def generate_presigned_url(
        self, ClientMethod: str, Params: dict[str, Any], ExpiresIn: int
    ) -> str:
        self.presign_calls.append(
            {"ClientMethod": ClientMethod, "Params": Params, "ExpiresIn": ExpiresIn}
        )
        return (
            f"https://signed.example/{Params['Bucket']}/{Params['Key']}"
            f"?X-Amz-Expires={ExpiresIn}"
        )


@pytest.fixture
def voice_fakes(monkeypatch: pytest.MonkeyPatch) -> tuple[FakePolly, FakeS3]:
    monkeypatch.setenv("AUDIO_BUCKET", "kohracall-audio-test")
    polly = FakePolly()
    s3 = FakeS3()
    monkeypatch.setattr(voice, "_polly", lambda: polly)
    monkeypatch.setattr(voice, "_s3", lambda: s3)
    return polly, s3


def test_synthesize_uses_kajal_neural_both_languages_and_uploads_mp3(
    voice_fakes: tuple[FakePolly, FakeS3],
) -> None:
    polly, s3 = voice_fakes
    keys = voice.synthesize(
        "b1",
        "KohraCall Red alert for train 12417.",
        "कोहरा-कॉल रेड अलर्ट: ट्रेन 12417।",
    )

    assert keys == {"en": "audio/b1/en.mp3", "hi": "audio/b1/hi.mp3"}
    assert polly.calls == [
        {
            "Engine": "neural",
            "VoiceId": "Kajal",
            "OutputFormat": "mp3",
            "LanguageCode": "en-IN",
            "Text": "KohraCall Red alert for train 12417.",
        },
        {
            "Engine": "neural",
            "VoiceId": "Kajal",
            "OutputFormat": "mp3",
            "LanguageCode": "hi-IN",
            "Text": "कोहरा-कॉल रेड अलर्ट: ट्रेन 12417।",
        },
    ]
    assert len(s3.put_calls) == 2
    en_put, hi_put = s3.put_calls
    assert en_put == {
        "Bucket": "kohracall-audio-test",
        "Key": "audio/b1/en.mp3",
        "Body": b"MP3:en-IN:KohraCall Red alert for train 12417.",
        "ContentType": "audio/mpeg",
    }
    assert hi_put["Bucket"] == "kohracall-audio-test"
    assert hi_put["Key"] == "audio/b1/hi.mp3"
    assert hi_put["Body"] == "MP3:hi-IN:कोहरा-कॉल रेड अलर्ट: ट्रेन 12417।".encode()
    assert hi_put["ContentType"] == "audio/mpeg"


def test_presign_audio_urls_returns_one_hour_get_urls(
    voice_fakes: tuple[FakePolly, FakeS3],
) -> None:
    _, s3 = voice_fakes
    urls = voice.presign_audio_urls(
        {"en": "audio/b1/en.mp3", "hi": "audio/b1/hi.mp3"}
    )
    assert urls == {
        "en": "https://signed.example/kohracall-audio-test/audio/b1/en.mp3?X-Amz-Expires=3600",
        "hi": "https://signed.example/kohracall-audio-test/audio/b1/hi.mp3?X-Amz-Expires=3600",
    }
    assert s3.presign_calls == [
        {
            "ClientMethod": "get_object",
            "Params": {"Bucket": "kohracall-audio-test", "Key": "audio/b1/en.mp3"},
            "ExpiresIn": 3600,
        },
        {
            "ClientMethod": "get_object",
            "Params": {"Bucket": "kohracall-audio-test", "Key": "audio/b1/hi.mp3"},
            "ExpiresIn": 3600,
        },
    ]
    assert voice.presign_audio_urls(None) == {}
    assert voice.presign_audio_urls({}) == {}
    assert len(s3.presign_calls) == 2
    assert voice.presign_audio_urls({"en": "audio/b1/en.mp3"}) == {
        "en": "https://signed.example/kohracall-audio-test/audio/b1/en.mp3?X-Amz-Expires=3600"
    }


def test_synthesize_rejects_empty_script_before_calling_polly(
    voice_fakes: tuple[FakePolly, FakeS3],
) -> None:
    polly, s3 = voice_fakes
    with pytest.raises(ValueError, match="Both English and Hindi scripts"):
        voice.synthesize("b1", "   ", "हिन्दी")
    assert polly.calls == []
    assert s3.put_calls == []


def test_missing_audio_bucket_raises(
    monkeypatch: pytest.MonkeyPatch,
    voice_fakes: tuple[FakePolly, FakeS3],
) -> None:
    monkeypatch.delenv("AUDIO_BUCKET", raising=False)
    with pytest.raises(RuntimeError, match="AUDIO_BUCKET"):
        voice.synthesize("b1", "English", "हिन्दी")
    with pytest.raises(RuntimeError, match="AUDIO_BUCKET"):
        voice.presign_audio_urls({"en": "audio/b1/en.mp3"})


def test_hindi_script_with_devanagari_digits_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    def on_call(fake_agent: Any, prompt: str, structured_output_model: Any) -> FakeAgentResult:
        _call_all_tools(fake_agent)
        return FakeAgentResult(
            agent.BriefingNarrative(
                headline="Hold pickup: 12417 arrives New Delhi at 09:15; connection 12011 risk is HIGH.",
                script_en=(
                    "KohraCall Red alert. Train 12417 arrives New Delhi at 09:15, 135 minutes "
                    "late. Leave home at 08:35."
                ),
                script_hi=(
                    "कोहरा-कॉल रेड अलर्ट: ट्रेन १२४१७ नई दिल्ली ०७:०० से ०९:१५ बजे पहुंचेगी, "
                    "१३५ मिनट देरी। पिकअप के लिए घर से ०८:३५ बजे निकलें।"
                ),
            )
        )

    _install_fake_agent(monkeypatch, on_call)
    outcome = agent.run_briefing("b-dev", _scenario_request_dict("kanpur-fog-night"))
    assert outcome["fallback"] is False
    assert "०९:१५" in outcome["script"].hi
    assert "१३५" in outcome["script"].hi
    assert "०८:३५" in outcome["script"].hi


def test_timeout_sets_cancel_signal_and_blocks_late_tool_steps(
    monkeypatch: pytest.MonkeyPatch,
    captured_steps: list[Step],
    model_spy: list[Any],
) -> None:
    monkeypatch.setattr(agent, "AGENT_TIMEOUT_SECONDS", 0.05)
    saw_cancel = threading.Event()
    late_done = threading.Event()

    class HangingAgent:
        def __init__(self, **kwargs: Any) -> None:
            self.tools = {item.tool_name: item for item in kwargs.get("tools", [])}

        def __call__(
            self,
            prompt: str,
            *,
            structured_output_model: Any = None,
            cancel_signal: threading.Event | None = None,
            **kwargs: Any,
        ) -> FakeAgentResult:
            if cancel_signal is not None and cancel_signal.wait(timeout=0.5):
                saw_cancel.set()
            # Late tool invocation after timeout/fallback must be suppressed.
            self.tools["get_schedule"]()
            late_done.set()
            return FakeAgentResult(_narrative())

    monkeypatch.setattr(agent, "Agent", HangingAgent)
    outcome = agent.run_briefing("b-timeout", _scenario_request_dict("kanpur-fog-night"))
    assert saw_cancel.wait(timeout=0.5)
    assert late_done.wait(timeout=0.5)
    assert outcome["fallback"] is True
    assert outcome["steps"] == 1
    assert [step.title for step in captured_steps] == ["Fallback: deterministic cascade briefing"]
