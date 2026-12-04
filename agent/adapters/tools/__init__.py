from .calculate import CalculateTool
from .recall import RecallTool
from .registry import ToolRegistry
from .remember import RememberTool


def LocalTools(store):
    """Compatibility factory for callers of the original built-in toolbox."""
    return ToolRegistry(CalculateTool(), RememberTool(store), RecallTool(store))
