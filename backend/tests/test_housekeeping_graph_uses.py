"""What a workflow's Usage card reads from its served graph, whatever shape a node has."""

import uuid

from app.services.housekeeping.service import _graph_uses


def test_a_graph_with_no_nodes_uses_nothing() -> None:
    assert _graph_uses(None) == ([], [])
    assert _graph_uses({"nodes": "none"}) == ([], [])


def test_only_well_formed_agent_and_table_references_are_read_once_each() -> None:
    agent, table = uuid.uuid4(), uuid.uuid4()
    graph: dict[str, object] = {
        "nodes": [
            "not a node",
            {"definition_id": "agent.run"},
            {"definition_id": "agent.run", "config": {"agent": "inline"}},
            {"definition_id": "agent.run", "config": {"agent": {"agent_id": 7}}},
            {"definition_id": "agent.run", "config": {"agent": {"agent_id": "not-a-uuid"}}},
            {"definition_id": "agent.run", "config": {"agent": {"agent_id": str(agent)}}},
            {"definition_id": "agent.run", "config": {"agent": {"agent_id": str(agent)}}},
            {"definition_id": "http.request", "config": {"agent": {"agent_id": str(uuid.uuid4())}}},
            {"definition_id": "table.record.get", "config": {"table": {"table_id": str(table)}}},
            {
                "definition_id": "table.record.get",
                "config": {"table": {"kind": "table", "table_id": str(table)}},
            },
        ]
    }

    assert _graph_uses(graph) == ([agent], [table])
