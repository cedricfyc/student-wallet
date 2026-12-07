"""All agent tools.

Importing this package imports the three tool modules, and the `@tool`
decorator inside them registers every function in the global REGISTRY.
To add a new tool: write it in one of the modules below (or a new module
that you import here) - no other wiring is needed.
"""

from studentwallet.tools.registry import (  # noqa: F401
    REGISTRY,
    ToolError,
    ToolKind,
    ToolRegistry,
    ToolSpec,
    tool,
)

# Imported for their side effect: registering the tools.
from studentwallet.tools import planning_tools, read_tools, write_tools  # noqa: F401,E402
