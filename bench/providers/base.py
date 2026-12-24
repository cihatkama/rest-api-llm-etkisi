"""Provider interface shared by all model back-ends."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

SYSTEM_PROMPT = (
    "You are an operations agent for an online bookstore. You can only act through the HTTP API tools "
    "you are given. Complete the user's request by calling the tools; never invent data that you have not "
    "read from the API. If a request cannot be fulfilled, do not force it; explain why. "
    "When you are done, reply with a short final answer for the user."
)


@dataclass
class EpisodeResult:
    final_answer: str = ""
    steps: int = 0                  # model turns
    input_tokens: int = 0
    output_tokens: int = 0
    stop: str = "end"               # end | max_steps | refusal | max_tokens | no_message | error
    error: str | None = None
    transcript: list = field(default_factory=list)
    cached_tokens: int = 0          # part of input_tokens served from the provider's cache
    served_model: str | None = None  # model id reported by the endpoint
    api_retries: int = 0
    api_wait_s: float = 0.0


class ApiUnavailable(Exception):
    """The model API could not be reached (quota, outage). Says nothing about the model under test."""


# execute(name, args) -> (rendered_result_text, is_error)
ExecuteFn = Callable[[str, dict], tuple]


class Provider:
    name = "base"

    def run(self, prompt: str, tools: list, execute: ExecuteFn, max_steps: int = 15) -> EpisodeResult:
        raise NotImplementedError
