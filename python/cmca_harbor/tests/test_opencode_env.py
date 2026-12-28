from cmca_harbor.opencode import _normalize_steps, _observed


def test_observation_joins_the_text_parts_the_model_received():
    event = {
        "type": "tool_use",
        "part": {
            "tool": "shell",
            "state": {
                "status": "completed",
                "output": "ls: no such file\n",
                "metadata": {"content": [{"type": "text", "text": "ls: no such file\n"}, {"type": "text", "text": "Exit code: 2"}]},
            },
        },
    }
    assert _observed(event)["part"]["state"]["output"] == "ls: no such file\nExit code: 2"


def test_failed_call_keeps_its_error_as_output():
    event = {"type": "tool_use", "part": {"tool": "read", "state": {"status": "error", "error": "EACCES: permission denied"}}}
    assert _observed(event)["part"]["state"]["output"] == "EACCES: permission denied"


def test_steps_are_closed_without_invented_metrics():
    events = [{"type": "text", "timestamp": 1}, {"type": "step_start"}, {"type": "tool_use"}]
    kinds = [e["type"] for e in _normalize_steps(events)]
    assert kinds == ["step_start", "text", "step_finish", "step_start", "tool_use", "step_finish"]


def test_codemode_step_is_named_after_its_single_mcp_call():
    state = {
        "status": "completed",
        "input": {"code": "return await tools.tickets.get_ticket({ id: 501 })"},
        "output": "{}",
        "metadata": {"metadata": {"toolCalls": [{"tool": "tickets.get_ticket", "status": "completed", "input": {"id": 501}}]}},
    }
    out = _observed({"type": "tool_use", "part": {"tool": "execute", "state": state}})["part"]
    assert out["tool"] == "tickets_get_ticket"
    assert out["state"]["input"] == {"id": 501}
    two = {**state, "metadata": {"metadata": {"toolCalls": [{"tool": "a.x"}, {"tool": "a.y"}]}}}
    assert _observed({"type": "tool_use", "part": {"tool": "execute", "state": two}})["part"]["tool"] == "execute"
