"""OpenAPI -> LLM tool definitions, and an HTTP executor for tool calls.

The conversion is deliberately generic and identical for every variant
(one tool per operation, parameters + body flattened into one JSON object),
mirroring how common OpenAPI-to-tool / OpenAPI-to-MCP generators work.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    method: str
    path: str
    path_params: list = field(default_factory=list)
    query_params: list = field(default_factory=list)
    body_params: list = field(default_factory=list)


def _resolve(schema: dict, components: dict) -> dict:
    """Inline every $ref so the tool schema is self-contained."""
    if isinstance(schema, dict):
        if "$ref" in schema:
            return _resolve(copy.deepcopy(components[schema["$ref"].split("/")[-1]]), components)
        return {k: _resolve(v, components) for k, v in schema.items()}
    if isinstance(schema, list):
        return [_resolve(v, components) for v in schema]
    return schema


def openapi_to_tools(spec: dict) -> list:
    components = spec.get("components", {}).get("schemas", {})
    tools = []
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            props, required = {}, []
            t = ToolSpec(name=op["operationId"], description="", input_schema={}, method=method.upper(), path=path)
            for p in op.get("parameters", []):
                s = _resolve(p.get("schema", {}), components)
                if p.get("description"):
                    s["description"] = p["description"]
                props[p["name"]] = s
                if p.get("required"):
                    required.append(p["name"])
                (t.path_params if p["in"] == "path" else t.query_params).append(p["name"])
            body = op.get("requestBody", {}).get("content", {}).get("application/json")
            if body:
                bs = _resolve(body["schema"], components)
                for name, s in bs.get("properties", {}).items():
                    props[name] = s
                    t.body_params.append(name)
                required += bs.get("required", [])
                if "example" in body:
                    op = {**op, "description": (op.get("description", "") +
                                                f"\nExample body: {json.dumps(body['example'])}").strip()}
            text = [f"{method.upper()} {path}"]
            if op.get("summary"):
                text.append(op["summary"])
            if op.get("description"):
                text.append(op["description"])
            t.description = "\n".join(text)
            t.input_schema = {"type": "object", "properties": props, "required": sorted(set(required))}
            tools.append(t)
    return tools


@dataclass
class CallRecord:
    tool: str
    args: dict
    status: int
    body: Any
    error: str | None = None  # transport/argument error (no HTTP request made)


class Executor:
    """Executes tool calls against an HTTP client (FastAPI TestClient or httpx.Client)."""

    def __init__(self, client, tools: list, max_body_chars: int = 6000):
        self.client = client
        self.tools = {t.name: t for t in tools}
        self.max_body_chars = max_body_chars
        self.log: list = []

    def __call__(self, name: str, args: dict) -> CallRecord:
        tool = self.tools.get(name)
        if tool is None:
            rec = CallRecord(name, args, 0, None, error=f"Unknown tool '{name}'.")
            self.log.append(rec)
            return rec
        args = dict(args or {})
        missing = [p for p in tool.path_params if p not in args]
        if missing:
            rec = CallRecord(name, args, 0, None, error=f"Missing path parameter(s): {', '.join(missing)}.")
            self.log.append(rec)
            return rec
        url = tool.path
        for p in tool.path_params:
            url = url.replace("{" + p + "}", str(args[p]))
        query = {k: args[k] for k in tool.query_params if k in args and args[k] is not None}
        body = {k: args[k] for k in tool.body_params if k in args}
        kwargs = {"params": query}
        if tool.method in ("POST", "PUT", "PATCH"):
            kwargs["json"] = body
        resp = self.client.request(tool.method, url, **kwargs)
        try:
            payload = resp.json()
        except ValueError:
            payload = resp.text
        rec = CallRecord(name, args, resp.status_code, payload)
        self.log.append(rec)
        return rec

    def render(self, rec: CallRecord) -> str:
        """What the model sees as the tool result: status line + body (truncated)."""
        if rec.error:
            return f"ERROR: {rec.error}"
        body = json.dumps(rec.body, ensure_ascii=False) if not isinstance(rec.body, str) else rec.body
        if len(body) > self.max_body_chars:
            body = body[: self.max_body_chars] + " ...[truncated]"
        return f"HTTP {rec.status}\n{body}"


def is_failed_call(rec: CallRecord) -> bool:
    """A call failed if it never reached the API, got a 4xx/5xx, or (D- design)
    returned HTTP 200 with a non-zero envelope code."""
    if rec.error or rec.status >= 400:
        return True
    return isinstance(rec.body, dict) and rec.body.get("c", 0) not in (0, None)
