"""Pydantic → JSON Schema helper for LLM function-calling APIs."""

from __future__ import annotations

from pydantic import BaseModel

from app.core.agents.tools.tool import Tool


def pydantic_to_json_schema(model_cls: type[BaseModel]) -> dict:
    """Return a JSON Schema dict for a Pydantic V2 model.

    Both Anthropic's ``input_schema`` field and OpenAI's ``parameters``
    field accept this format verbatim.

    ``additionalProperties: false`` tells the model the declared
    arguments are the only ones; the registry rejects any other key
    (unless the model opts into ``extra="allow"``).
    """
    schema = model_cls.model_json_schema()
    if model_cls.model_config.get("extra") != "allow":
        schema.setdefault("additionalProperties", False)
    return schema


def tool_to_anthropic_schema(tool: Tool, qualified_name: str) -> dict:
    """Serialize a tool in the shape Anthropic's tool-use API expects."""
    return {
        "name": qualified_name,
        "description": tool.description,
        "input_schema": pydantic_to_json_schema(tool.parameters),
    }


def tool_to_openai_schema(tool: Tool, qualified_name: str) -> dict:
    """Serialize a tool in the shape OpenAI's function-calling API expects."""
    return {
        "type": "function",
        "function": {
            "name": qualified_name,
            "description": tool.description,
            "parameters": pydantic_to_json_schema(tool.parameters),
        },
    }
