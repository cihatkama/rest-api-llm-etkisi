import pytest

from bench.robust import holm, sign_flip_p, summarise


def test_sign_flip_is_exact():
    assert sign_flip_p([1.0] * 13) == 2 / 2 ** 13
    assert sign_flip_p([0.0] * 13) == 1
    assert sign_flip_p([1.0, -1.0]) == 1


def test_holm():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_contrast_estimate_and_error_exclusion():
    base = dict(failed_calls=0, model_turns=1, input_tokens=1, output_tokens=1)
    rows = [{**base, "variant": v, "task": t, "success": v != "BP", "tool_calls": 5 if v == "BP" else 1, "stop": "end"}
            for v in ("GD", "GP", "BD", "BP") for t in ("a", "b")]
    rows.append({**rows[0], "success": False, "stop": "error"})
    text = summarise(rows)
    assert "Episodes: 8" in text
    assert "| tool calls | design without docs (GP - BP) | -4.00 |" in text
