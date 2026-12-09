from enum import Enum


class ToolKind(str, Enum):
    READ = "read"
    PLAN = "plan"
    WRITE = "write"

default_cost = {ToolKind.READ: 1, ToolKind.PLAN: 3, ToolKind.WRITE: 5}