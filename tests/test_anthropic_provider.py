"""Credentials and error handling of the Claude back-end, without any network access."""
from types import SimpleNamespace

import anthropic
import pytest

from bench.providers.anthropic_provider import AnthropicProvider
from bench.providers.base import ApiUnavailable


def _error(cls, status, message):
    exc = cls.__new__(cls)
    Exception.__init__(exc, message)
    exc.message, exc.status_code = message, status
    return exc


def _provider(exc):
    def create(**kw):
        raise exc
    p = AnthropicProvider.__new__(AnthropicProvider)
    p.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    p.model, p.effort, p.max_tokens = "m", "medium", 1000
    return p


def test_own_key_goes_to_anthropic_only(monkeypatch):
    monkeypatch.setenv("BENCH_ANTHROPIC_API_KEY", "bench")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "other")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://localhost:1")
    client = AnthropicProvider(model="m").client
    assert client.api_key == "bench" and client.base_url.host == "api.anthropic.com"


@pytest.mark.parametrize("exc", [
    _error(anthropic.RateLimitError, 429, "rate limit"),
    _error(anthropic.BadRequestError, 400, "Your credit balance is too low"),
])
def test_unavailable_api_is_not_a_model_failure(exc):
    with pytest.raises(ApiUnavailable):
        _provider(exc).run("hi", [], None)
