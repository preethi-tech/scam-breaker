"""The zero-storage scanner finds a canary in every form a leak could take, and nothing where there is none."""
import base64
import json

from scripts.verify_zero_storage import Canaries, found


def test_text_canaries_are_found_however_they_were_written():
    c = Canaries()
    needles = c.needles()
    for leaked in (
        f"log: caller said {c.english}".encode(),
        f"payload {c.english.lower()}".encode(),
        json.dumps({"text": c.hindi}).encode(),  # \\uXXXX escapes
        json.dumps({"text": c.hindi}, ensure_ascii=False).encode(),
        f"x{c.hindi}y".encode("utf-16-le"),
    ):
        assert found(needles, leaked) == ["text"], leaked[:30]


def test_audio_canaries_are_found_raw_hex_or_base64_at_any_alignment():
    c = Canaries()
    needles = c.needles()
    for prefix in (b"", b"a", b"ab", b"abc"):
        stream = prefix + bytes(50) + c.audio + bytes(50)
        assert found(needles, stream) == ["audio"]
        assert found(needles, base64.b64encode(stream)) == ["audio"], f"base64 after {len(prefix)} bytes"
    assert found(needles, c.audio.hex().encode()) == ["audio"]


def test_the_caller_number_canary_is_found_as_typed_into_a_log():
    c = Canaries()
    assert found(c.needles(), f"incoming call from +91 {c.number}".encode()) == ["number"]


def test_nothing_is_found_in_clean_data_and_each_run_has_new_canaries():
    a, b = Canaries(), Canaries()
    assert a.english != b.english and a.audio != b.audio and a.number != b.number
    assert found(a.needles(), b.english.encode() + b.audio + bytes(1000)) == []
