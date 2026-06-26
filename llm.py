"""Thin OpenAI-compatible client pointed at vLLM. No streaming — responses come
back whole. Swap models by changing LLM_MODEL in the environment; nothing here
is model-specific."""
from __future__ import annotations
from openai import OpenAI
from config import settings

_client = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)


def chat(messages: list[dict], tools: list[dict] | None = None,
         tool_choice: str = "auto", guided_json: dict | None = None,
         temperature: float = 0.2):
    """One non-streaming chat completion.

    - `tools` enables the function-calling loop (used by the agent).
    - `guided_json` forces the output to match a JSON schema via vLLM's
      structured-decoding backend (used by extraction tools). This is what lets
      a 7B model be reliable for structured output regardless of its 'IQ'.
    """
    kwargs: dict = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = tool_choice
    if guided_json is not None:
        kwargs["extra_body"] = {"guided_json": guided_json}
    return _client.chat.completions.create(**kwargs)
