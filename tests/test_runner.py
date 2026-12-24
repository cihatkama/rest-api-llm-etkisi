"""End-to-end tests of the runner without any network access."""
import argparse
from types import SimpleNamespace

from bench import run
from bench.providers.anthropic_provider import AnthropicProvider
from bench.tasks import TASKS_BY_ID


def _args(**kw):
    base = dict(provider="oracle", model=None, effort="medium", base_url=None, temperature=0.0, max_steps=15,
                reasoning_effort=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_oracle_solves_every_task_in_every_variant():
    for v in ("GD", "GP", "BD", "BP"):
        for t in TASKS_BY_ID.values():
            row = run.run_episode(_args(), v, t, 0)
            assert row["success"], (v, t.id, row["final_answer"])


class FakeMessages:
    """Scripted stand-in for client.messages: plays back canned responses."""

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def create(self, **kw):
        self.calls.append(kw)
        return self.script.pop(0)


def _resp(stop, *blocks):
    return SimpleNamespace(stop_reason=stop, content=list(blocks),
                           usage=SimpleNamespace(input_tokens=100, output_tokens=10))


def test_anthropic_loop_with_fake_client(monkeypatch):
    script = [
        _resp("tool_use", SimpleNamespace(type="tool_use", id="t1", name="patch_orders_orderId",
                                          input={"orderId": 3, "status": "paid"})),
        _resp("end_turn", SimpleNamespace(type="text", text="Order 3 is now paid.")),
    ]
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.client = SimpleNamespace(messages=FakeMessages(script))
    provider.model, provider.effort, provider.max_tokens = "claude-opus-5-5", "medium", 1000
    monkeypatch.setattr(run, "make_provider", lambda args, task, design: provider)
    row = run.run_episode(_args(provider="anthropic"), "GD", TASKS_BY_ID["T08"], 0)
    assert row["success"] and row["tool_calls"] == 1 and row["input_tokens"] == 200
    sent = provider.client.messages.calls[1]["messages"][-1]
    assert sent["role"] == "user" and sent["content"][0]["type"] == "tool_result"
    assert sent["content"][0]["content"].startswith("HTTP 200")


def test_refusal_is_recorded_not_success(monkeypatch):
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.client = SimpleNamespace(messages=FakeMessages([_resp("refusal")]))
    provider.model, provider.effort, provider.max_tokens = "claude-opus-5-5", "medium", 1000
    monkeypatch.setattr(run, "make_provider", lambda args, task, design: provider)
    row = run.run_episode(_args(provider="anthropic"), "GD", TASKS_BY_ID["T01"], 0)
    assert not row["success"] and row["stop"] == "refusal"
