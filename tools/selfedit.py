"""Self-edit tools — let the agent read, author, and modify its OWN tools at
runtime, then hot-reload them into the registry so they're immediately callable.

Writes are sandboxed to the workspace dir (the agent cannot touch core modules or
anything outside it); core tool sources are readable for inspiration but not
writable. This is the 'agent improves its own tooling mid-task' capability."""
from __future__ import annotations
import os
import re
import importlib.util
import traceback

from registry import tool, names as _names
from config import settings

WS = settings.workspace_dir
CORE_DIR = os.path.dirname(__file__)          # the tools/ package dir (read-only)
os.makedirs(WS, exist_ok=True)


def _safe_name(name: str) -> str:
    base = os.path.basename(name)
    if not base.endswith(".py"):
        base += ".py"
    if not re.fullmatch(r"[A-Za-z0-9_]+\.py", base):
        raise ValueError("tool file name must be alphanumeric/underscore + .py")
    return base


def _load(path: str) -> list[str]:
    """Exec a tool module by path; its @tool decorators (re-)register into the
    global registry. Returns the names that newly appeared."""
    before = set(_names())
    modname = "ws_" + os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(modname, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return sorted(set(_names()) - before)


def load_workspace_tools() -> list[str]:
    """Register any previously-authored workspace tools (call at startup)."""
    loaded: list[str] = []
    if os.path.isdir(WS):
        for f in sorted(os.listdir(WS)):
            if f.endswith(".py") and not f.startswith("_"):
                try:
                    loaded += _load(os.path.join(WS, f))
                except Exception:
                    pass
    return loaded


@tool(
    name="list_tool_files", category="selfedit",
    description="List the agent's own tool source files: read-only core modules, editable workspace tools, and all currently registered tool names.",
    parameters={"type": "object", "properties": {}},
)
def list_tool_files() -> dict:
    core = [f for f in os.listdir(CORE_DIR) if f.endswith(".py") and f != "__init__.py"]
    ws = [f for f in os.listdir(WS) if f.endswith(".py")] if os.path.isdir(WS) else []
    return {"core_readonly": sorted(core), "workspace_editable": sorted(ws), "registered_tools": _names()}


@tool(
    name="read_tool", category="selfedit",
    description="Read the source of one tool module by filename (e.g. 'extract.py' from core, or 'my_tool.py' from workspace). Inspect how a tool works before editing or authoring a new one.",
    parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
)
def read_tool(name: str) -> dict:
    base = os.path.basename(name)
    for d, loc in ((WS, "workspace"), (CORE_DIR, "core")):
        p = os.path.join(d, base)
        if os.path.isfile(p):
            return {"name": base, "location": loc, "source": open(p).read()}
    return {"error": f"no tool file '{base}'"}


@tool(
    name="write_tool", category="selfedit",
    description="Create or overwrite an editable WORKSPACE tool module (sandboxed). The source must define one or more @tool functions (import the decorator with 'from registry import tool'). Hot-reloads so the new tool is callable immediately. Returns the newly registered tool names.",
    parameters={"type": "object", "properties": {
        "name": {"type": "string", "description": "workspace file name, e.g. 'sentiment_tool.py'"},
        "content": {"type": "string", "description": "full Python source"},
    }, "required": ["name", "content"]},
)
def write_tool(name: str, content: str) -> dict:
    try:
        base = _safe_name(name)
    except ValueError as e:
        return {"error": str(e)}
    path = os.path.join(WS, base)
    open(path, "w").write(content)
    try:
        return {"written": base, "registered": _load(path) or "(no new @tool found)"}
    except Exception as e:
        return {"written": base, "reload_error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc()[-700:]}


@tool(
    name="edit_tool", category="selfedit",
    description="Edit a WORKSPACE tool by exact string replacement, then hot-reload. Call read_tool first to get the exact text. Core tools are read-only.",
    parameters={"type": "object", "properties": {
        "name": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"},
    }, "required": ["name", "old_string", "new_string"]},
)
def edit_tool(name: str, old_string: str, new_string: str) -> dict:
    base = os.path.basename(name)
    path = os.path.join(WS, base)
    if not os.path.isfile(path):
        return {"error": f"workspace tool '{base}' not found — use write_tool to create it (core tools are read-only)"}
    src = open(path).read()
    if old_string not in src:
        return {"error": "old_string not found in file"}
    if src.count(old_string) > 1:
        return {"error": "old_string is not unique — add more context"}
    open(path, "w").write(src.replace(old_string, new_string))
    try:
        return {"edited": base, "registered": _load(path)}
    except Exception as e:
        return {"edited": base, "reload_error": f"{type(e).__name__}: {e}"}
