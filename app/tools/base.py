
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable


def prop(type_: str, description: str) -> dict[str, str]:
    return {"type": type_, "description": description}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    label: str
    run: Callable[[dict[str, Any]], Awaitable[str]]
    risk_level: str = "low"
    timeout_s: int = 10

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.properties, "required": list(self.required)}

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def signature(self) -> str:
        args = ", ".join(
            f"{k}{'' if k in self.required else '?'}: {v.get('type', 'string')}" for k, v in self.properties.items()
        )
        return f"{self.name}({args}) - {self.description}"
