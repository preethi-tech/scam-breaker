from collections import defaultdict

import pytest
from conftest import SCENARIOS, FakeClock, flatten_cues

from server.risk_engine import CUE_TYPES, NONE, SPEAK, WARN, RiskEngine


def run(cues, clock=None):
    eng = RiskEngine("s1", clock=clock or FakeClock())
    decisions = [eng.add_cue(c, conf) for c, conf in cues]
    return eng, decisions


# ---- hard negatives: never a spoken intervention ----

def test_genuine_bank_otp_check_is_silent():
    _, d = run([("MONEY_MOVEMENT", 0.9)])
    assert SPEAK not in d and WARN not in d


def test_courier_delivery_is_silent():
    _, d = run([])
    assert d == []


def test_hospital_payment_is_silent():
    _, d = run([("MONEY_MOVEMENT", 0.8)])
    assert d == [NONE]


def test_bank_fraud_team_warns_but_never_speaks():
    # Two categories, but score 55 is below the 75 speak threshold.
    _, d = run([("AUTHORITY_CLAIM", 0.6), ("MONEY_MOVEMENT", 0.9)])
    assert d[-1] == WARN
    assert SPEAK not in d


# ---- scams: escalation ----

def test_digital_arrest_full_escalation_speaks():
    eng, d = run([("AUTHORITY_CLAIM", 0.95), ("ARREST_THREAT", 0.9), ("SECRECY_DEMAND", 0.9),
                  ("DONT_HANG_UP", 0.9), ("MONEY_MOVEMENT", 0.9)])
    assert eng.score == 100
    assert d[-1] == SPEAK


def test_two_categories_below_75_do_not_speak():
    # Customs-parcel case: AUTHORITY + ARREST = 55. The spec's rule holds
    # speech until score >= 75, so this warns; the transfer request pushes it over.
    eng, d = run([("AUTHORITY_CLAIM", 0.9), ("ARREST_THREAT", 0.85)])
    assert d[-1] == WARN
    eng.add_cue("MONEY_MOVEMENT", 0.8)
    assert eng.decide() == SPEAK


def test_single_category_never_speaks_even_at_max_repeats():
    _, d = run([("SECRECY_DEMAND", 0.99)] * 5)
    assert SPEAK not in d


def test_low_confidence_cue_is_ignored():
    eng, d = run([("AUTHORITY_CLAIM", 0.3), ("ARREST_THREAT", 0.4)])
    assert eng.score == 0 and d == [NONE, NONE]


def test_unknown_cue_is_rejected():
    eng = RiskEngine("s1", clock=FakeClock())
    with pytest.raises(ValueError):
        eng.add_cue("MADE_UP", 0.9)


# ---- user controls ----

def test_user_stop_resets_score_and_clears_cues():
    clock = FakeClock()
    eng, _ = run([("AUTHORITY_CLAIM", 0.9), ("SECRECY_DEMAND", 0.9), ("MONEY_MOVEMENT", 0.9)], clock)
    assert eng.score > 75
    assert eng.reset() == 0
    assert eng.cues == [] and eng.score == 0


def test_cooldown_suppresses_intervention_for_three_minutes():
    clock = FakeClock()
    eng, _ = run([("AUTHORITY_CLAIM", 0.9), ("ARREST_THREAT", 0.9), ("MONEY_MOVEMENT", 0.9)], clock)
    eng.reset()
    clock.t = 60
    assert eng.add_cue("AUTHORITY_CLAIM", 0.9) == NONE
    eng.add_cue("ARREST_THREAT", 0.9)
    assert eng.add_cue("MONEY_MOVEMENT", 0.9) == NONE
    clock.t = 181
    assert eng.decide() == SPEAK


# ---- batch metrics over labelled scenarios ----

def test_scenarios_are_well_formed():
    assert len(SCENARIOS) == 20
    assert len({s["id"] for s in SCENARIOS}) == 20
    assert sum(s["label"] == "genuine" for s in SCENARIOS) == 10
    assert {s["language"] for s in SCENARIOS} == {"en", "hi", "ta", "hinglish"}
    for s in SCENARIOS:
        assert s["label"] in {"genuine", "scam"}
        for turn in s["turns"]:
            assert turn["speaker"] in {"caller", "user"} and turn["text"]
            assert all(c in CUE_TYPES and 0 <= conf <= 1 for c, conf in turn["cues"])
            # Cues come only from the caller leg: the user's speech is never analysed.
            assert turn["speaker"] == "caller" or not turn["cues"]


def test_scenario_set_false_positive_rate_and_recall():
    by_lang: dict[str, dict[str, int]] = defaultdict(lambda: {"genuine": 0, "fp": 0, "scam": 0, "hit": 0})
    for s in SCENARIOS:
        spoke = SPEAK in run(flatten_cues(s))[1]
        row = by_lang[s["language"]]
        row[s["label"]] += 1
        row["fp" if s["label"] == "genuine" else "hit"] += spoke
    print(f"\n{'language':<10}{'genuine':>8}{'spoken FP':>10}{'scams':>7}{'recall':>8}")
    for lang, r in sorted(by_lang.items()):
        recall = r["hit"] / r["scam"] if r["scam"] else float("nan")
        print(f"{lang:<10}{r['genuine']:>8}{r['fp']:>10}{r['scam']:>7}{recall:>8.2f}")
    fp = sum(r["fp"] for r in by_lang.values())
    hits = sum(r["hit"] for r in by_lang.values())
    scams = sum(r["scam"] for r in by_lang.values())
    assert fp == 0, "spoken false positive on a genuine call"
    assert hits / scams >= 0.95
