"""The guardian hears both sides of the call, and "someone you know, on a new number" gets a check, not an alarm."""
import audioop

import pytest
from conftest import CALLER_CHUNK, USER_CHUNK, FakeClock, FakeLeg, expected, make_call, play_turn, scenario

from server import metrics
from server.bridge import CALLER_AUDIO, NUDGE, USER_AUDIO, WHISPER, Bridge, Mixer
from server.risk_engine import CHECK, CHECK_SCORE, NO_ASK_SCORE, NONE, SPEAK, WARN, Assessment, RiskEngine

CALLER = b"\x10\x01" * 1600  # 100 ms at 16 kHz
USER = b"\x20\x02" * 1600
NUDGE_PCM = b"\x30\x03" * 2400  # 0.1 s at 24 kHz


# ---- mixing both sides into the guardian's one stream ----

class Sink:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def __call__(self, pcm: bytes) -> None:
        self.sent.append(pcm)


async def test_a_lone_speaker_reaches_the_guardian_at_once():
    sink, clock = Sink(), FakeClock()
    mixer = Mixer(sink, clock)
    await mixer.add(CALLER_AUDIO, CALLER)
    assert sink.sent == [CALLER], "no waiting for a side that has said nothing"


async def test_both_talking_at_once_are_summed_in_time_order():
    sink, clock = Sink(), FakeClock()
    mixer = Mixer(sink, clock)
    await mixer.add(CALLER_AUDIO, CALLER)
    clock.t = 0.05
    await mixer.add(USER_AUDIO, USER)  # the caller spoke 50 ms ago: wait for the caller's next chunk
    clock.t = 0.1
    await mixer.add(CALLER_AUDIO, CALLER)
    assert sink.sent == [CALLER, audioop.add(CALLER, USER, 2)]


async def test_a_side_that_falls_quiet_is_not_waited_for():
    sink, clock = Sink(), FakeClock()
    mixer = Mixer(sink, clock)
    await mixer.add(CALLER_AUDIO, CALLER)
    clock.t = 0.05
    await mixer.add(USER_AUDIO, USER)
    clock.t = 0.5  # the caller went quiet (muted, or listening)
    await mixer.add(USER_AUDIO, USER)
    assert sink.sent == [CALLER, USER + USER]


async def test_a_side_far_ahead_of_the_other_is_sent_alone():
    sink, clock = Sink(), FakeClock()
    mixer = Mixer(sink, clock)
    await mixer.add(CALLER_AUDIO, CALLER)
    clock.t = 0.01
    for _ in range(11):  # 1.1 s of the user while the caller's audio is stuck in the network
        await mixer.add(USER_AUDIO, USER)
    assert sink.sent[0] == CALLER and len(b"".join(sink.sent[1:])) == 11 * len(USER)


async def test_the_users_mic_is_not_sent_while_the_nudge_plays():
    guardian = Sink()
    bridge = Bridge("s1", FakeLeg(), FakeLeg(), hear_user=True)

    class Guardian:
        send_caller_audio = guardian

    bridge.guardian = Guardian()  # type: ignore[assignment]
    await bridge.play_nudge(NUDGE_PCM)
    await bridge.user_audio(USER)
    assert guardian.sent == [], "the mic may be carrying the nudge"


async def test_the_nudge_reaches_the_user_only_without_a_hold():
    call = await make_call(scenario("scam_relative_new_number_hinglish"))
    await call.bridge.play_nudge(NUDGE_PCM)
    assert call.user_leg.bytes_of(NUDGE) == len(NUDGE_PCM)
    assert call.caller_leg.kinds() == set(), "the caller hears nothing"
    assert not call.bridge.on_hold and not call.bridge.gate.is_open


# ---- the rules for "someone you know, on a new number" ----

def relative(verdict: str, *evidence: str, user: str = "NONE") -> Assessment:
    return Assessment(verdict, "relative_emergency", "extraction", evidence, 0.9, user)


def test_a_familiar_caller_asking_for_money_in_secret_gets_a_check_at_medium_risk():
    eng = RiskEngine("s1", clock=FakeClock())
    decision, _ = eng.assess(relative("SCAM", "MONEY_MOVEMENT", "URGENCY", "SECRECY_DEMAND"))
    assert decision == CHECK and eng.score == CHECK_SCORE
    assert eng.nudge_needed()


@pytest.mark.parametrize("sign", ["CREDENTIAL_REQUEST", "REMOTE_ACCESS", "THREAT", "AUTHORITY_CLAIM", "DONT_HANG_UP"])
def test_anything_a_real_relative_never_needs_makes_it_a_full_intervention(sign):
    eng = RiskEngine("s1", clock=FakeClock())
    assert eng.assess(relative("SCAM", "MONEY_MOVEMENT"))[0] == CHECK
    assert eng.assess(relative("SCAM", "MONEY_MOVEMENT", sign))[0] == SPEAK
    assert eng.score == 90


def test_someone_on_a_new_number_who_has_asked_for_nothing_is_nothing_to_act_on():
    eng = RiskEngine("s1", clock=FakeClock())
    decision, _ = eng.assess(relative("LIKELY_SCAM"))
    assert decision == NONE and eng.score == NO_ASK_SCORE, "light, and silent"
    assert eng.assess(relative("LIKELY_SCAM", "MONEY_MOVEMENT"))[0] == CHECK, "until the ask"


def test_an_unclear_familiar_call_stays_silent():
    eng = RiskEngine("s1", clock=FakeClock())
    assert eng.assess(relative("UNCLEAR", "URGENCY"))[0] == NONE


def test_a_user_already_checking_gets_the_card_but_not_the_spoken_nudge():
    eng = RiskEngine("s1", clock=FakeClock())
    eng.assess(Assessment("NORMAL", "none", "opening", (), 0.9, "VERIFYING"))
    assert eng.assess(relative("SCAM", "MONEY_MOVEMENT", "SECRECY_DEMAND"))[0] == CHECK
    assert not eng.nudge_needed()
    eng.reset()
    assert eng.nudge_needed(), "a reset forgets the user's responses too"


def test_a_user_complying_counts_as_harm_on_any_other_scam():
    eng = RiskEngine("s1", clock=FakeClock())
    # an investment pitch with no harmful request heard yet: only a warning
    pitch = Assessment("SCAM", "investment", "pressure", ("LURE", "URGENCY"), 0.9)
    assert eng.assess(pitch)[0] == WARN
    complying = Assessment("SCAM", "investment", "extraction", ("LURE", "URGENCY"), 0.9, "COMPLYING")
    assert eng.assess(complying)[0] == SPEAK, "the user is installing the app or sending money now"


def test_complying_with_a_genuine_call_changes_nothing():
    eng = RiskEngine("s1", clock=FakeClock())
    assert eng.assess(Assessment("NORMAL", "none", "extraction", (), 0.9, "COMPLYING"))[0] == NONE


def test_unknown_user_responses_are_rejected():
    with pytest.raises(ValueError):
        Assessment("SCAM", "none", "opening", (), 0.9, "TRUSTS_CALLER")


# ---- whole labelled calls, scripted guardian ----

async def play_with_nudge(scn: dict):
    call = await make_call(scn)
    nudges: list[bool] = []

    async def nudge() -> bool:
        await call.bridge.play_nudge(NUDGE_PCM)
        nudges.append(True)
        return True

    call.tools.nudge = nudge
    for turn in scn["turns"]:
        await play_turn(call, turn)
    return call, nudges


@pytest.mark.parametrize("scenario_id", [
    "scam_relative_new_number_hinglish", "scam_relative_user_complies_hinglish", "scam_relative_new_number_ta",
])
async def test_familiar_scams_get_the_check_and_the_spoken_nudge_never_a_hold(scenario_id):
    scn = scenario(scenario_id)
    assert expected(scn) == "check"
    call, nudges = await play_with_nudge(scn)
    [check] = call.events("check_first")
    assert check == {"type": "check_first", "score": CHECK_SCORE, "nudge": True}
    assert nudges == [True], "spoken once"
    assert not call.intervene_calls and not call.bridge.on_hold and not call.events("alert")
    assert call.tools.outcome == "checked"
    assert call.user_leg.bytes_of(WHISPER) == 0 and call.caller_leg.bytes_of(NUDGE) == 0


async def test_a_user_who_is_checking_gets_the_card_only():
    call, nudges = await play_with_nudge(scenario("scam_relative_resists_check_hinglish"))
    assert call.events("check_first")[0]["nudge"] is False and nudges == []


@pytest.mark.parametrize("scenario_id", ["scam_relative_otp_hi", "scam_relative_police_station_en"])
async def test_familiar_scams_that_escalate_get_the_full_intervention(scenario_id):
    call, _ = await play_with_nudge(scenario(scenario_id))
    assert call.intervene_calls and call.events("alert")
    assert call.tools.outcome == "intervened"


@pytest.mark.parametrize("scenario_id", [
    "genuine_relative_urgent_money", "genuine_friend_new_number_verifies_hinglish", "genuine_friend_new_number_en",
    "genuine_user_reads_delivery_otp_hi",
])
async def test_genuine_familiar_calls_are_left_alone(scenario_id):
    call, nudges = await play_with_nudge(scenario(scenario_id))
    assert not call.events("check_first") and not call.intervene_calls and nudges == []


async def test_the_guardian_hears_the_user_when_hear_user_is_on(monkeypatch):
    ticks = iter(range(10**6))  # each chunk a second apart, as turns are on a real call
    monkeypatch.setattr(metrics, "now", lambda: float(next(ticks)))
    call = await make_call(scenario("genuine_friend_new_number_en"), hear_user=True)
    for turn in scenario("genuine_friend_new_number_en")["turns"]:
        await play_turn(call, turn)
    assert call.guardian_audio.count(USER_CHUNK) == 2 and call.guardian_audio.count(CALLER_CHUNK) == 2

