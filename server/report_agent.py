"""The report agent: a second, separate Gemini agent that runs after a call, not during it.

It turns the labels the guardian already produced (the kind of scam, the tactic types, the language) into two short
texts the user can send: a summary for the 1930 complaint and a message to family. Text in, text out: no audio, no
transcript, no name, no phone number. It never runs on the live call path; it is asked for only when the user opens
the Report screen, and any failure or delay returns None so the template report still works.
"""
import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field

from server.config import settings

log = logging.getLogger("scambreaker.report")

TIMEOUT_SECONDS = 12.0
APP_NAME = "scambreaker-report"
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "ta": "Tamil", "hinglish": "simple Hindi written in Roman letters"}


class Narration(BaseModel):
    complaint_summary: str = Field(description="2 to 4 plain sentences in English for the 1930 complaint")
    family_message: str = Field(description="2 to 3 calm sentences to a family member, in the requested language")


Narrator = Callable[[str | None, list[str], str], Awaitable[Narration | None]]

INSTRUCTION = """You write two short texts after a suspicious phone call, for the person who received it.
You are given only labels: the kind of scam and the tactics the caller used. You were not given what was said, and
you must not invent details: no names, numbers, amounts, places, times or quotes. Use only the labels.

1. complaint_summary: 2 to 4 factual sentences in English for the National Cyber Crime Helpline (1930) complaint.
   Say what kind of call it was and which tactics the caller used. Never say money was lost.
2. family_message: 2 to 3 calm, plain sentences from the user to a family member, in the language asked for. Say
   the user got a suspicious call, what the caller tried, that they did not give anything away, and ask them to be
   careful of similar calls. Do not alarm. Do not ask for money.
"""


def build_prompt(scenario: str | None, cue_types: list[str], language: str) -> str:
    return json.dumps({
        "kind_of_scam": scenario or "unknown",
        "tactics_used_by_caller": cue_types,
        "family_message_language": LANGUAGE_NAMES.get(language, "English"),
    })


async def narrate(scenario: str | None, cue_types: list[str], language: str) -> Narration | None:
    """The agent's two texts, or None if the model is unreachable, too slow or answers badly."""
    try:
        return await asyncio.wait_for(_run(scenario, cue_types, language), TIMEOUT_SECONDS)
    except Exception as exc:  # the template report must always be available
        log.warning("report agent skipped error=%s", type(exc).__name__)
        return None


async def _run(scenario: str | None, cue_types: list[str], language: str) -> Narration:
    agent = Agent(
        name="report_writer", model=settings.report_model, instruction=INSTRUCTION,
        output_schema=Narration, generate_content_config=types.GenerateContentConfig(temperature=0.3),
    )
    sessions = InMemorySessionService()
    runner = Runner(app_name=APP_NAME, agent=agent, session_service=sessions)
    session = await sessions.create_session(app_name=APP_NAME, user_id="report", session_id=uuid.uuid4().hex)
    message = types.Content(role="user", parts=[types.Part(text=build_prompt(scenario, cue_types, language))])
    text = ""
    async for event in runner.run_async(user_id="report", session_id=session.id, new_message=message):
        if event.is_final_response() and event.content and event.content.parts:
            text = "".join(part.text or "" for part in event.content.parts)
    return Narration.model_validate_json(text)
