"""Tests of the OpenAI-compatible back-end without any network access."""
import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from openai.types.chat import ChatCompletion

from bench import run
from bench.analyze import summarise
from bench.providers import openai_compat as oc
from bench.providers.base import ApiUnavailable, EpisodeResult

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _completion(message, finish="stop", usage=(100, 10, 150)):
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": "m-served",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", **message}}],
        "usage": dict(zip(("prompt_tokens", "completion_tokens", "total_tokens"), usage))})


def _provider(script, max_retries=2):
    p = oc.OpenAICompatProvider.__new__(oc.OpenAICompatProvider)
    sent = []

    def create(**kw):
        sent.append(json.loads(json.dumps(kw)))
        item = script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    p.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    p.model, p.temperature, p.reasoning_effort, p.max_retries = "m", 1.0, None, max_retries
    return p, sent


def _rate_limit(quota_id="GenerateRequestsPerMinutePerProjectPerModel-FreeTier", delay="3s"):
    """Shaped like Gemini's real reply: a list, which the SDK leaves out of str(exc)."""
    body = [{"error": {"code": 429, "details": [{"violations": [{"quotaId": quota_id}]}, {"retryDelay": delay}]}}]
    response = httpx.Response(429, json=body, request=httpx.Request("POST", GEMINI))
    return openai.RateLimitError("Error code: 429", response=response, body=None)


def test_thought_signature_is_sent_back_and_thinking_tokens_counted():
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"},
            "extra_content": {"google": {"thought_signature": "SIG"}}}
    p, sent = _provider([_completion({"content": None, "tool_calls": [call]}, "tool_calls"),
                         _completion({"content": "done"})])
    res = p.run("hi", [], lambda n, a: ("HTTP 200\n{}", False))
    assert res.final_answer == "done" and res.stop == "end"
    assert sent[1]["messages"][2]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "SIG"
    assert (res.input_tokens, res.output_tokens) == (200, 100)


def test_rate_limit_is_retried(monkeypatch):
    monkeypatch.setattr(oc.time, "sleep", lambda s: None)
    p, _ = _provider([_rate_limit(), _completion({"content": "ok"})])
    res = p.run("hi", [], None)
    assert res.stop == "end" and res.api_retries == 1


def test_server_delay_is_read():
    assert oc.suggested_delay(_rate_limit(delay="17.5s")) == 17.5


def test_daily_quota_raises_at_once(monkeypatch):
    monkeypatch.setattr(oc.time, "sleep", lambda s: pytest.fail("must not wait"))
    p, _ = _provider([_rate_limit("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "45127s")])
    with pytest.raises(ApiUnavailable):
        p.run("hi", [], None)


def test_gemini_key_only_goes_to_gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert oc.resolve_api_key(GEMINI) == "g"
    assert oc.resolve_api_key("http://localhost:11434/v1") == "not-needed"


def test_quota_stop_then_resume(monkeypatch, tmp_path):
    state = {"n": 0, "quota": 2}

    class P:
        def run(self, *a, **k):
            state["n"] += 1
            if state["n"] > state["quota"]:
                raise ApiUnavailable("quota")
            return EpisodeResult(final_answer="?")

    monkeypatch.setattr(run, "make_provider", lambda *a: P())
    out = tmp_path / "r.jsonl"
    argv = ["--provider", "openai", "--model", "m", "--tasks", "T01", "--out", str(out)]
    with pytest.raises(SystemExit):
        run.main(argv)
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2
    state["quota"] = 99
    run.main(argv + ["--resume"])
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["variant"] for r in rows) == ["BD", "BP", "GD", "GP"]


def test_errors_are_not_counted_as_model_failures():
    base = dict(provider="openai", model="m", variant="GD", design="good", docs="rich", task="T01", category="lookup",
                tool_calls=1, failed_calls=0, recovered=False, input_tokens=1, output_tokens=1)
    text = summarise([{**base, "success": True, "stop": "end"}, {**base, "success": False, "stop": "error"}])
    assert "| GD | good | rich | 1 | 100.0 |" in text and "Excluded: 1" in text
