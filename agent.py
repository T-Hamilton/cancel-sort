"""The tool-calling loop. Runs the model until it stops requesting tools, then
returns the final message. `emit` receives discrete STEP events (tool_call /
tool_result / final) — this drives the live UI timeline. It is NOT token
streaming: each event is a completed step, and the final answer arrives whole."""
from __future__ import annotations
import json
from typing import Callable, Optional

import registry
from llm import chat
from config import settings

SYSTEM = """You are Cancel-Sort, an agent that finds and structures customer
grievance / complaint / cancellation reasons inside heterogeneous documents
(support complaints, emails, contracts, financial filings, scanned forms).

Tools and when to reach for them:
- list_documents / extract_text / get_metadata — enumerate and read the corpus.
- process_document(doc_id) — sort ONE document end to end (parse -> classify -> save).
- extract_cancellation_info / classify_document_type / map_reason_to_taxonomy — the AI core.
- stats / aggregate / crosstab / query_findings / discover_themes — explore what's been found.
- list_tool_files / read_tool / write_tool / edit_tool — read and improve your OWN tools at
  runtime. Workspace tools are editable and hot-reload on save; core tools are read-only. When a
  task needs a capability you don't have, author a new @tool with write_tool, then call it.

Work in small steps. Prefer calling a tool over guessing. Save confident findings and flag
uncertain ones. When you've answered the request, reply in plain text without calling a tool."""


def run_agent(user_message: str, history: Optional[list[dict]] = None,
              emit: Optional[Callable[[dict], None]] = None,
              max_steps: Optional[int] = None) -> dict:
    max_steps = max_steps or settings.max_agent_steps
    emit = emit or (lambda _e: None)

    messages: list[dict] = [{"role": "system", "content": SYSTEM}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user_message})

    steps: list[dict] = []

    for _ in range(max_steps):
        resp = chat(messages, tools=registry.specs())
        msg = resp.choices[0].message

        # No tool calls → this is the final answer.
        if not msg.tool_calls:
            final = msg.content or ""
            emit({"type": "final", "content": final})
            return {"final": final, "steps": steps}

        # Re-append the assistant turn (with its tool calls) before the results.
        messages.append({
            "role": "assistant",
            "content": msg.content,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ],
        })

        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            emit({"type": "tool_call", "name": name, "args": args})
            try:
                result = registry.call(name, args)
            except Exception as e:  # tools never crash the loop
                result = {"error": f"{type(e).__name__}: {e}"}
            steps.append({"tool": name, "args": args, "result": result})
            emit({"type": "tool_result", "name": name, "result": result})

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": name,
                "content": json.dumps(result, default=str)[:8000],
            })

    emit({"type": "final", "content": "(reached max steps)"})
    return {"final": "(reached max steps)", "steps": steps}
