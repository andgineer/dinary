"""The chat's tools as a model sees them, and the record of what they did."""

import allure

from dinary_analytics.chat_tools import ChatTools, tool_name, tool_schema


@allure.epic("Analytics")
@allure.feature("Chat")
def test_tool_name_cleans_python_names():
    def _query_ledger_fn(sql: str) -> str:
        return ""

    def _propose_view(baskets: list[dict], default_basket: str) -> str:
        return ""

    assert tool_name(_query_ledger_fn) == "query_ledger"
    assert tool_name(_propose_view) == "propose_view"

    # Marimo prefixes cell-defined functions with `_cell_<id>_`; it must be stripped.
    _query_ledger_fn.__name__ = "_cell_nHfw_query_ledger_fn"
    _propose_view.__name__ = "_cell_nHfw_propose_view"
    assert tool_name(_query_ledger_fn) == "query_ledger"
    assert tool_name(_propose_view) == "propose_view"


@allure.epic("Analytics")
@allure.feature("Chat")
def test_tool_schema_types_and_required():
    def _propose_view(baskets: list[dict], default_basket: str, chart_type: str = "bar") -> str:
        """Propose a view."""
        return ""

    schema = tool_schema(_propose_view)
    fn = schema["function"]
    assert fn["name"] == "propose_view"
    assert fn["description"] == "Propose a view."
    props = fn["parameters"]["properties"]
    assert props["baskets"]["type"] == "array"
    assert props["default_basket"]["type"] == "string"
    # chart_type has a default -> not required
    assert set(fn["parameters"]["required"]) == {"baskets", "default_basket"}


def _tools() -> ChatTools:
    def _query_ledger_fn(sql: str) -> str:
        return f"ran {sql}"

    def _propose_view(baskets: list[dict]) -> str:
        if not baskets:
            raise ValueError("no baskets")
        return "draft set"

    return ChatTools([_query_ledger_fn, _propose_view])


@allure.epic("Analytics")
@allure.feature("Chat")
def test_reading_the_ledger_is_told_apart_from_changing_the_draft():
    tools = _tools()
    assert (tools.has_run, tools.may_have_changed_views) == (False, False)
    assert tools.call("query_ledger", {"sql": "SELECT 1"}) == "ran SELECT 1"
    assert (tools.has_run, tools.may_have_changed_views) == (True, False)
    assert tools.call("propose_view", {"baskets": [{}]}) == "draft set"
    assert tools.may_have_changed_views


@allure.epic("Analytics")
@allure.feature("Chat")
def test_tool_errors_go_back_to_the_model_as_text():
    tools = _tools()
    assert tools.call("propose_view", {"baskets": []}) == "Tool propose_view failed: no baskets"
    assert "unexpected keyword" in tools.call("propose_view", {"wrong": 1})
    assert tools.call("drop_tables", {}) == "Unknown tool drop_tables"
