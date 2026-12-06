"""Make the synthetic audio fixtures for mock calls with Cloud Text-to-Speech.

Usage:
  python scripts/synthesize_scenarios.py          # dry run: prints the plan and an estimated cost, calls nothing
  python scripts/synthesize_scenarios.py --run    # synthesizes missing files (uses credits)
  python scripts/synthesize_scenarios.py --run --force   # re-synthesizes everything

Writes raw 16-bit little-endian mono PCM to tests/fixtures/ (git-ignored):
  <scenario_id>/<NN>_<speaker>.pcm   16 kHz, one file per turn (caller: male voice, user: female voice)
  notice_en.pcm, notice_hi.pcm       16 kHz, "AI scam protection is active for this call."
  intervention_<en|hi|ta>.pcm        24 kHz, the recorded warning, played the instant an intervention starts
  nudge_<en|hi|ta>.pcm               24 kHz, "call them back on their saved number first", for "check first" calls
All voices are synthetic; no real person's voice or call is used.
"""
import argparse
import io
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.guardian_agent import INTERVENTION_LINES, NUDGE_LINES  # noqa: E402
from server.mock_call_streamer import FIXTURES_DIR, NOTICE_TEXT, turn_fixture  # noqa: E402
from server.scenarios import SCENARIOS  # noqa: E402

LANGUAGE_CODES = {  # Hinglish lines are romanised
    "en": "en-IN", "hi": "hi-IN", "ta": "ta-IN", "hinglish": "en-IN",
    "te": "te-IN", "kn": "kn-IN", "ml": "ml-IN", "bn": "bn-IN", "mr": "mr-IN",
}
VOICE_TIERS = ("Neural2", "Wavenet", "Standard")  # preferred first
PRICE_PER_MILLION_CHARS = {"Neural2": 16.0, "Wavenet": 16.0, "Standard": 4.0}


@dataclass(frozen=True)
class Job:
    path: Path
    text: str
    language_code: str
    gender: str  # "MALE" or "FEMALE"
    rate: int


def plan(root: Path) -> list[Job]:
    jobs: list[Job] = []
    for scn in SCENARIOS:
        for index, turn in enumerate(scn["turns"]):
            gender = "MALE" if turn["speaker"] == "caller" else "FEMALE"
            path = turn_fixture(root, scn["id"], index, turn["speaker"])
            jobs.append(Job(path, turn["text"], LANGUAGE_CODES[scn["language"]], gender, 16_000))
    for lang, text in NOTICE_TEXT.items():
        jobs.append(Job(root / f"notice_{lang}.pcm", text, LANGUAGE_CODES[lang], "FEMALE", 16_000))
    for lang, text in INTERVENTION_LINES.items():
        jobs.append(Job(root / f"intervention_{lang}.pcm", text, LANGUAGE_CODES[lang], "FEMALE", 24_000))
    for lang, text in NUDGE_LINES.items():
        jobs.append(Job(root / f"nudge_{lang}.pcm", text, LANGUAGE_CODES[lang], "FEMALE", 24_000))
    return jobs


def pick_voices(client, texttospeech) -> dict[tuple[str, str], tuple[str, str]]:
    """(language_code, gender) -> (voice name, tier). Chooses the best available tier, deterministically."""
    chosen: dict[tuple[str, str], tuple[str, str]] = {}
    for code in sorted(set(LANGUAGE_CODES.values())):
        voices = client.list_voices(language_code=code).voices
        for gender in ("MALE", "FEMALE"):
            for tier in VOICE_TIERS:
                names = sorted(
                    v.name for v in voices
                    if code in v.language_codes and tier in v.name
                    and texttospeech.SsmlVoiceGender(v.ssml_gender).name == gender
                )
                if names:
                    chosen[(code, gender)] = (names[0], tier)
                    break
            else:
                raise RuntimeError(f"no {gender} voice for {code}")
    return chosen


def wav_to_pcm(wav_bytes: bytes, expected_rate: int) -> bytes:
    with wave.open(io.BytesIO(wav_bytes)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (expected_rate, 1, 2):
            raise RuntimeError(f"unexpected audio format {wav.getparams()}")
        return wav.readframes(wav.getnframes())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="store_true", help="call Cloud Text-to-Speech (uses credits)")
    parser.add_argument("--force", action="store_true", help="re-synthesize files that already exist")
    parser.add_argument("--out", type=Path, default=FIXTURES_DIR)
    args = parser.parse_args()

    jobs = [j for j in plan(args.out) if args.force or not j.path.exists()]
    chars = sum(len(j.text) for j in jobs)
    high = chars / 1e6 * max(PRICE_PER_MILLION_CHARS.values())
    print(f"{len(jobs)} files to synthesize, {chars} characters, at most about ${high:.2f}, into {args.out}")
    for code in sorted({j.language_code for j in jobs}):
        print(f"  {code}: {sum(j.language_code == code for j in jobs)} files")
    if not args.run:
        print("Dry run: nothing was sent. Add --run to synthesize.")
        return 0
    if not jobs:
        return 0

    from google.cloud import texttospeech

    client = texttospeech.TextToSpeechClient()
    voices = pick_voices(client, texttospeech)
    for (code, gender), (name, tier) in sorted(voices.items()):
        print(f"  voice {code} {gender}: {name} ({tier})")
    for n, job in enumerate(jobs, 1):
        name, _ = voices[(job.language_code, job.gender)]
        response = client.synthesize_speech(
            input=texttospeech.SynthesisInput(text=job.text),
            voice=texttospeech.VoiceSelectionParams(language_code=job.language_code, name=name),
            audio_config=texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.LINEAR16, sample_rate_hertz=job.rate
            ),
        )
        job.path.parent.mkdir(parents=True, exist_ok=True)
        job.path.write_bytes(wav_to_pcm(response.audio_content, job.rate))
        print(f"  [{n}/{len(jobs)}] {job.path.relative_to(args.out)}")
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
