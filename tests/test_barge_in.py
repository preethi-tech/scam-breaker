"""Barge-in: people talking over the warning, and the user stopping it. Scripted guardian, no cloud.

On a live call the caller does not stop talking because a warning started, and noise never stops at all. The
warning must still reach the user whole, never the caller, and Stop must end it at once.
"""
from conftest import make_call, scenario

from server.bridge import CALLER_AUDIO, USER_AUDIO, WHISPER
from server.risk_engine import Assessment

SPEAK_NOW = Assessment("SCAM", "digital_arrest", "pressure", ("AUTHORITY_CLAIM", "THREAT", "SECRECY_DEMAND"), 0.9)
CALLER = b"\x11\x01" * 800  # 100 ms of 16 kHz caller audio
NOISE = bytes(range(256)) * 12  # loud broadband noise, voiced by the energy check
USER = b"\x22\x02" * 800
MODEL = b"\x33\x03" * 2400  # 100 ms of 24 kHz model audio


async def warned_call():
    """A call in the middle of its warning: the guardian has started speaking and has not finished its turn,
    as with Gemini, whose warning streams in chunks. (The scripted stand-in plays its whole clip at once.)"""
    call = await make_call(scenario("scam_digital_arrest_cbi"))

    async def start_speaking(language: str) -> None:
        call.intervene_calls.append(language)
        await call.bridge.model_audio(MODEL)  # the first chunk of the warning

    call.tools.intervene = start_speaking
    await call.tools.assess(SPEAK_NOW)
    assert call.intervene_calls == ["en"]
    assert call.bridge.gate.is_open and call.bridge.on_hold
    return call


async def test_the_caller_talking_through_the_warning_never_cuts_it_or_hears_it():
    call = await warned_call()
    before = call.user_leg.bytes_of(WHISPER)
    for _ in range(30):  # three seconds of the caller talking (and noise) while the model's follow-up streams
        await call.bridge.caller_audio(CALLER)
        await call.bridge.caller_audio(NOISE)
        await call.bridge.model_audio(MODEL)
    assert call.user_leg.bytes_of(WHISPER) == before + 30 * len(MODEL), "every chunk of the warning reached the user"
    assert call.caller_leg.bytes_of(WHISPER) == 0, "and none reached the caller"
    assert call.user_leg.bytes_of(CALLER_AUDIO) == 0, "the user does not hear the caller over the warning"
    assert call.guardian_audio.count(CALLER) == 30, "the guardian keeps listening to the caller"
    assert call.bridge.gate.dropped_chunks == 0


async def test_the_user_talking_during_the_warning_reaches_neither_the_caller_nor_the_guardian():
    call = await warned_call()
    for _ in range(10):
        await call.bridge.user_audio(USER)
        await call.bridge.model_audio(MODEL)
    assert call.caller_leg.bytes_of(USER_AUDIO) == 0, "the call is on hold both ways"
    assert USER not in call.guardian_audio, "nor the guardian: the user's mic may be carrying the warning"
    assert call.user_leg.bytes_of(WHISPER) >= 10 * len(MODEL)


async def test_stop_during_the_warning_ends_it_at_the_very_next_chunk():
    call = await warned_call()
    await call.bridge.model_audio(MODEL)
    heard = call.user_leg.bytes_of(WHISPER)
    await call.tools.user_stop()
    for _ in range(5):
        await call.bridge.model_audio(MODEL)  # the model is still mid-sentence
    assert call.user_leg.bytes_of(WHISPER) == heard, "not one more chunk of warning after Stop"
    assert call.bridge.gate.dropped_chunks == 5
    await call.bridge.caller_audio(CALLER)
    await call.bridge.user_audio(USER)
    assert call.user_leg.bytes_of(CALLER_AUDIO) == len(CALLER), "the call is off hold: the user hears the caller"
    assert call.caller_leg.bytes_of(USER_AUDIO) == len(USER), "and the caller hears the user"


async def test_after_stop_a_continuing_scam_cannot_speak_again_during_the_cooldown():
    call = await warned_call()
    await call.tools.user_stop()
    await call.tools.assess(SPEAK_NOW)
    assert call.intervene_calls == ["en"], "one warning, not a second one in the cooldown"
    assert not call.bridge.gate.is_open
