from app.graph import build_graph


def test_langgraph_connection_point_is_local_passthrough() -> None:
    state = {"raw": {"id": "m0"}}
    assert build_graph().invoke(state) == state
