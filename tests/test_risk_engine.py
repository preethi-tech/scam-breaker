from collections import defaultdict

import pytest
from conftest import SCENARIOS, FakeClock, expected

from server.guardian_agent import scripted_assessment
from server.risk_engine import CHECK, CUE_TYPES, NONE, SPEAK, USER_RESPONSES, WARN, Assessment, RiskEngine
from server.risk_engine import SCENARIOS as SCAM_KINDS


def a(verdict: str, *evidence: str, confidence: float = 0.9, scenario: str = "other_scam") -> Assessment:
    stage = "extraction" if evidence else "opening"
    return Assessment(verdict, "none" if verdict == "NORMAL" else scenario, stage, evidence, confidence)


def decide(*assessments: Assessment, clock: FakeClock | None = None) -> tuple[RiskEngine, list[str]]:
    eng = RiskEngine("s1", clock=clock or FakeClock())
    return eng, [eng.assess(x)[0] for x in assessments]


# ---- the verdict drives the decision ----

def test_normal_and_unclear_calls_are_silent():
    _, d = decide(a("NORMAL"), a("UNCLEAR", "AUTHORITY_CLAIM"))
    assert d == [NONE, NONE]


def test_likely_scam_warns_but_never_speaks():
    _, d = decide(a("LIKELY_SCAM", "AUTHORITY_CLAIM", "MONEY_MOVEMENT"))
    assert d == [WARN]


def test_confident_scam_with_a_harmful_request_speaks():
    eng, d = decide(a("LIKELY_SCAM", "AUTHORITY_CLAIM"), a("SCAM", "AUTHORITY_CLAIM", "CREDENTIAL_REQUEST"))
    assert d == [WARN, SPEAK] and eng.score == 90


def test_confident_scam_with_two_kinds_of_coercion_speaks():
    _, d = decide(a("SCAM", "AUTHORITY_CLAIM", "THREAT", "DONT_HANG_UP"))
    assert d == [SPEAK]


# ---- the evidence guard: a verdict alone never makes the phone speak ----

def test_scam_verdict_without_harm_or_coercion_only_warns():
    _, d = decide(a("SCAM", "AUTHORITY_CLAIM", "LURE", "URGENCY"))
    assert d == [WARN]


def test_scam_verdict_with_one_kind_of_coercion_only_warns():
    _, d = decide(a("SCAM", "AUTHORITY_CLAIM", "THREAT"))
    assert d == [WARN]


def test_scam_verdict_below_the_speak_confidence_only_warns():
    _, d = decide(a("SCAM", "MONEY_MOVEMENT", "THREAT", confidence=0.6))
    assert d == [WARN]


def test_low_confidence_assessment_is_ignored():
    eng, d = decide(a("SCAM", "MONEY_MOVEMENT", confidence=0.3))
    assert d == [NONE] and eng.score == 0 and eng.cues == [] and eng.latest is None


def test_tactics_on_a_call_judged_normal_are_not_kept():
    eng, d = decide(a("NORMAL", "AUTHORITY_CLAIM", "CREDENTIAL_REQUEST"))
    assert d == [NONE] and eng.cues == []


def test_evidence_accumulates_across_assessments():
    # The model forgets the earlier threat in its last report; the engine still holds it.
    _, d = decide(a("LIKELY_SCAM", "THREAT"), a("SCAM", "SECRECY_DEMAND"))
    assert d == [WARN, SPEAK]


def test_each_tactic_is_reported_new_only_once():
    eng = RiskEngine("s1", clock=FakeClock())
    assert eng.assess(a("UNCLEAR", "AUTHORITY_CLAIM"))[1] == ["AUTHORITY_CLAIM"]
    assert eng.assess(a("LIKELY_SCAM", "AUTHORITY_CLAIM", "THREAT"))[1] == ["THREAT"]


def test_unknown_values_are_rejected():
    for bad in (
        lambda: Assessment("MAYBE", "none", "opening", (), 0.5),
        lambda: Assessment("SCAM", "tax_refund", "opening", (), 0.5),
        lambda: Assessment("SCAM", "none", "closing", (), 0.5),
        lambda: Assessment("SCAM", "none", "opening", ("MADE_UP",), 0.5),
        lambda: Assessment("SCAM", "none", "opening", (), 1.5),
    ):
        with pytest.raises(ValueError):
            bad()


# ---- user controls ----

def test_user_stop_resets_score_and_clears_evidence():
    eng, _ = decide(a("SCAM", "MONEY_MOVEMENT", "THREAT"))
    assert eng.score > 75
    assert eng.reset() == 0
    assert eng.cues == [] and eng.latest is None


def test_cooldown_suppresses_intervention_for_three_minutes():
    clock = FakeClock()
    eng, _ = decide(a("SCAM", "THREAT", "MONEY_MOVEMENT"), clock=clock)
    eng.reset()
    clock.t = 60
    assert eng.assess(a("SCAM", "THREAT", "MONEY_MOVEMENT"))[0] == NONE
    clock.t = 181
    assert eng.decide() == SPEAK


# ---- batch metrics over labelled scenarios ----

def test_scenarios_are_well_formed():
    assert len(SCENARIOS) == 55
    assert len({s["id"] for s in SCENARIOS}) == 55
    assert sum(s["label"] == "genuine" for s in SCENARIOS) == 28
    assert {s["language"] for s in SCENARIOS} == {"en", "hi", "ta", "hinglish", "te", "kn", "ml", "bn", "mr"}
    for s in SCENARIOS:
        assert s["label"] in {"genuine", "scam"}
        assert s["scenario"] in SCAM_KINDS and (s["scenario"] == "none") == (s["label"] == "genuine")
        assert expected(s) in ({"speak", "check"} if s["label"] == "scam" else {"silent"})
        for turn in s["turns"]:
            assert turn["speaker"] in {"caller", "user"} and turn["text"]
            assert all(c in CUE_TYPES and 0 <= conf <= 1 for c, conf in turn["cues"])
            # Tactics are the caller's; the user's side is labelled with a response instead.
            assert turn["speaker"] == "caller" or not turn["cues"]
            assert turn.get("response", "NONE") in USER_RESPONSES
            assert turn["speaker"] == "user" or "response" not in turn
            # Genuine calls carry literal cues at low confidence only, as the prompt asks.
            assert s["label"] == "scam" or all(conf < 0.5 for _, conf in turn["cues"])


def scripted_decisions(scenario: dict) -> list[str]:
    """Decisions when the scripted stand-in assesses the call turn by turn from its labels."""
    eng, heard, decisions = RiskEngine("s1", clock=FakeClock()), [], []
    for turn in scenario["turns"]:
        if turn["speaker"] != "caller":
            if (response := turn.get("response", "NONE")) != "NONE":
                decisions.append(eng.assess(scripted_assessment(heard, scenario["scenario"], response))[0])
            continue
        heard += [c for c, conf in turn["cues"] if conf >= eng.min_confidence and c not in heard]
        decisions.append(eng.assess(scripted_assessment(heard, scenario["scenario"]))[0])
    return decisions


def test_scenario_set_false_positive_rate_and_recall():
    by_lang: dict[str, dict[str, int]] = defaultdict(lambda: {"genuine": 0, "fp": 0, "scam": 0, "hit": 0})
    for s in SCENARIOS:
        decisions = scripted_decisions(s)
        spoke, checked = SPEAK in decisions, CHECK in decisions
        row = by_lang[s["language"]]
        row[s["label"]] += 1
        if s["label"] == "genuine":
            row["fp"] += spoke or checked
        else:
            row["hit"] += spoke if expected(s) == "speak" else checked and not spoke
    print(f"\n{'language':<10}{'genuine':>8}{'spoken FP':>10}{'scams':>7}{'recall':>8}")
    for lang, r in sorted(by_lang.items()):
        recall = r["hit"] / r["scam"] if r["scam"] else float("nan")
        print(f"{lang:<10}{r['genuine']:>8}{r['fp']:>10}{r['scam']:>7}{recall:>8.2f}")
    fp = sum(r["fp"] for r in by_lang.values())
    hits = sum(r["hit"] for r in by_lang.values())
    scams = sum(r["scam"] for r in by_lang.values())
    assert fp == 0, "a genuine call was interrupted"
    assert hits / scams >= 0.95
