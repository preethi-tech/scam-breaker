"""The post-call report agent: labels in, two texts out, and never a reason for the report to fail."""
import json

from fastapi.testclient import TestClient
from test_api import run_call

from server import report_agent
from server.main import create_app
from server.report_agent import Narration
from server.repository import InMemoryRepository
from server.tools import format_report


def make_client(tmp_path, narrator):
    return TestClient(create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False, narrator=narrator))


def test_the_agent_is_given_labels_only():
    prompt = json.loads(report_agent.build_prompt("digital_arrest", ["THREAT", "DONT_HANG_UP"], "hinglish"))
    assert set(prompt) == {"kind_of_scam", "tactics_used_by_caller", "family_message_language"}
    assert prompt["family_message_language"].startswith("simple Hindi")


def test_a_summary_and_family_message_reach_the_report(tmp_path):
    seen: list[tuple] = []

    async def narrator(scenario, cues, language):
        seen.append((scenario, cues, language))
        return Narration(complaint_summary="A fake CBI call.", family_message="I got a scam call.")

    with make_client(tmp_path, narrator) as client:
        _, _, session_id = run_call(client, "scam_digital_arrest_cbi")
        body = client.get(f"/api/report/{session_id}").json()
    assert "Summary: A fake CBI call." in body["report"] and body["family_message"] == "I got a scam call."
    [(scenario, cues, _)] = seen
    assert scenario == "digital_arrest" and "THREAT" in cues


def test_a_failing_agent_leaves_the_template_report(tmp_path):
    async def narrator(*_):
        return None

    with make_client(tmp_path, narrator) as client:
        _, _, session_id = run_call(client, "scam_digital_arrest_cbi")
        body = client.get(f"/api/report/{session_id}").json()
    assert "Summary:" not in body["report"] and "threatened the user" in body["report"]
    assert body["family_message"] == ""


async def test_the_agent_returns_none_when_the_model_fails(monkeypatch):
    async def broken(*_):
        raise RuntimeError("model unreachable")

    monkeypatch.setattr(report_agent, "_run", broken)
    assert await report_agent.narrate("investment", ["LURE"], "en") is None


def test_the_template_report_has_no_summary_line_without_one():
    assert "Summary:" not in format_report("s1", {}, [], None)
