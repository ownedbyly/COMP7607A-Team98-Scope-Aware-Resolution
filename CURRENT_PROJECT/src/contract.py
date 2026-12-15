"""Validate the small, closed subset of JSON Schema used in this project."""
from src.ollama_client import strict_json


def conforms(value, schema):
    if "anyOf" in schema:
        return any(conforms(value, sub) for sub in schema["anyOf"])
    kind = schema["type"]
    if isinstance(kind, list):
        return any(conforms(value, {**schema,"type":item}) for item in kind)
    if "enum" in schema and value not in schema["enum"]:
        return False
    if kind == "object":
        fields = schema["properties"]
        if schema.get("additionalProperties") is not False or set(schema["required"]) != set(fields):
            raise ValueError("Expected closed object with all fields required")
        return (isinstance(value, dict) and set(value) == set(fields)
                and all(conforms(value[k], s) for k,s in fields.items()))
    if kind == "array":
        return isinstance(value, list) and all(conforms(x, schema["items"]) for x in value)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return type(value) is bool
    if kind == "null":
        return value is None
    raise ValueError("Unsupported schema type")


def check_content(text, schema):
    try:
        obj = strict_json(text)
    except (ValueError, TypeError):
        return False
    return conforms(obj, schema)
