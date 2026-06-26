"""Importing this package registers all tools with the registry.
Add new tool modules here as they land."""
from . import extract   # noqa: F401  AI-core: classify / extract / map_to_taxonomy
from . import store     # noqa: F401  save / stats / aggregate / crosstab / query / discover_themes
from . import ingest    # noqa: F401  list_documents / extract_text / get_metadata / process_document
from . import selfedit  # noqa: F401  list_tool_files / read_tool / write_tool / edit_tool

# Register any tools the agent previously authored into its workspace.
selfedit.load_workspace_tools()
# from . import selfedit # read_tool / write_tool / edit_tool             (next)
