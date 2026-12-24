import json

from bench.app import VARIANTS, create_app
from bench.tools import openapi_to_tools


def _texts(node, found):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("summary", "description", "example", "examples") and k != "title":
                found.append(v)
            _texts(v, found)
    elif isinstance(node, list):
        for v in node:
            _texts(v, found)
    return found


def test_poor_docs_have_no_human_text():
    for v in ("GP", "BP"):
        spec = create_app(v).openapi()
        assert _texts(spec["paths"], []) == [], v
        assert '"title"' not in json.dumps(spec["paths"])


def test_rich_docs_describe_every_operation_and_parameter():
    for v in ("GD", "BD"):
        for t in openapi_to_tools(create_app(v).openapi()):
            assert "\n" in t.description, t.name  # summary/description present
            for name, s in t.input_schema["properties"].items():
                assert "description" in s or s.get("type") == "array", (v, t.name, name)


def test_tool_names_follow_design():
    names = {v: {t.name for t in openapi_to_tools(create_app(v).openapi())} for v in VARIANTS}
    assert names["GD"] == names["GP"] and names["BD"] == names["BP"]
    assert "get_books_bookId" in names["GD"] and "post_api_fetchBk" in names["BD"]
    for t in openapi_to_tools(create_app("GD").openapi()):
        assert "$ref" not in json.dumps(t.input_schema)
