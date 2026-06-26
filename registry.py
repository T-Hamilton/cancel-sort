"""Tool registry. One source of truth for what the agent can do and what the
UI can list. Tools declare their OpenAI function spec explicitly — no signature
introspection magic, so what the model sees is exactly what's on the page."""
from __future__ import annotations
from typing import Callable, Any


class Tool:
    def __init__(self, fn: Callable, name: str, description: str, parameters: dict, category: str):
        self.fn = fn
        self.name = name
        self.description = description
        self.parameters = parameters
        self.category = category

    def spec(self) -> dict:
        """OpenAI tool-calling schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def card(self) -> dict:
        """Lighter shape for the UI tool palette."""
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "parameters": self.parameters.get("properties", {}),
        }


_REGISTRY: dict[str, Tool] = {}


def tool(*, name: str | None = None, description: str = "", parameters: dict | None = None, category: str = "general"):
    """Decorator. Registers the function and its function-calling schema."""
    def deco(fn: Callable) -> Callable:
        t = Tool(
            fn=fn,
            name=name or fn.__name__,
            description=description or (fn.__doc__ or "").strip(),
            parameters=parameters or {"type": "object", "properties": {}},
            category=category,
        )
        _REGISTRY[t.name] = t
        return fn
    return deco


def specs() -> list[dict]:
    """Tool schemas to hand the LLM."""
    return [t.spec() for t in _REGISTRY.values()]


def cards() -> list[dict]:
    """Tool descriptions for the UI palette."""
    return [t.card() for t in _REGISTRY.values()]


def names() -> list[str]:
    return list(_REGISTRY)


def get(name: str) -> Tool:
    return _REGISTRY[name]


def call(name: str, args: dict | None = None) -> Any:
    if name not in _REGISTRY:
        return {"error": f"unknown tool '{name}'", "available": names()}
    return _REGISTRY[name].fn(**(args or {}))
