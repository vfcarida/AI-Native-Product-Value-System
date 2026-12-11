"""Unit tests for DynamicStageManager DAG validation, mutation, and DOT export (W5-02)."""

from __future__ import annotations

import pytest

from product_value_system.orchestrator import DynamicStageManager, Stage, WorkflowCycleError

pytestmark = pytest.mark.unit


def test_add_stage_after_and_before() -> None:
    s1 = Stage("s1")
    s2 = Stage("s2", depends_on=["s1"])
    s3 = Stage("s3", depends_on=["s2"])
    mgr = DynamicStageManager([s1, s2, s3])

    mid = Stage("security_review")
    mgr.add_stage(mid, after="s1", before="s2")
    ordered = [s.name for s in mgr.resolve_dependencies()]
    assert ordered == ["s1", "security_review", "s2", "s3"]
    assert mgr.has_stage("security_review") is True
    assert mgr.get_stage("security_review") is mid


def test_add_stage_before_only_and_append_end() -> None:
    s1 = Stage("s1")
    mgr = DynamicStageManager([s1])
    pre = Stage("pre")
    post = Stage("post")
    mgr.add_stage(pre, before="s1")
    mgr.add_stage(post)
    ordered = [s.name for s in mgr.resolve_dependencies()]
    assert ordered.index("pre") < ordered.index("s1")
    assert set(ordered) == {"pre", "s1", "post"}


def test_add_stage_validation_errors() -> None:
    s1 = Stage("s1")
    mgr = DynamicStageManager([s1])
    with pytest.raises(ValueError, match="already exists"):
        mgr.add_stage(Stage("s1"))
    with pytest.raises(KeyError, match="after"):
        mgr.add_stage(Stage("s2"), after="missing")
    with pytest.raises(KeyError, match="before"):
        mgr.add_stage(Stage("s2"), before="missing")
    with pytest.raises(WorkflowCycleError, match="self-referential"):
        mgr.add_stage(Stage("self"), after="self")
    with pytest.raises(WorkflowCycleError, match="self-referential"):
        mgr.add_stage(Stage("self2"), before="self2")


def test_add_stage_creating_cycle_is_rejected_and_rolled_back() -> None:
    a = Stage("a")
    b = Stage("b", depends_on=["a"])
    mgr = DynamicStageManager([a, b])
    c = Stage("c")
    with pytest.raises(WorkflowCycleError, match="cycle"):
        mgr.add_stage(c, after="b", before="a")
    # Rollback keeps original graph clean
    assert [s.name for s in mgr.list_stages()] == ["a", "b"]
    assert a.depends_on == []
    assert mgr.validate_workflow().is_valid is True


def test_remove_stage_records_reason_and_detaches_dependents() -> None:
    s1 = Stage("s1")
    s2 = Stage("s2", depends_on=["s1"])
    s3 = Stage("s3", depends_on=["s2"])
    mgr = DynamicStageManager([s1, s2, s3])

    assert mgr.remove_stage("s2", reason="already_completed") is True
    assert mgr.remove_stage("unknown") is False
    assert [s.name for s in mgr.resolve_dependencies()] == ["s1", "s3"]
    assert s3.depends_on == []
    removed = mgr.get_removed_stages()
    assert len(removed) == 1
    assert removed[0].stage_name == "s2"
    assert removed[0].reason == "already_completed"


def test_remove_leaf_stage_without_dependents() -> None:
    mgr = DynamicStageManager([Stage("a"), Stage("b", depends_on=["a"])])
    assert mgr.remove_stage("b", reason="optional") is True
    assert [s.name for s in mgr.list_stages()] == ["a"]


def test_modify_stage_params_and_merge_metadata() -> None:
    s1 = Stage("s1", timeout_seconds=5.0, metadata={"a": 1})
    mgr = DynamicStageManager([s1])
    mgr.modify_stage_params(
        "s1", timeout_seconds=30.0, tags=["fast", "core"], metadata={"b": 2}, merge_metadata=True
    )
    assert s1.timeout_seconds == 30.0
    assert s1.tags == {"fast", "core"}
    assert s1.metadata == {"a": 1, "b": 2}

    mgr.modify_stage_params("s1", metadata={"only": 9})
    assert s1.metadata == {"only": 9}


def test_modify_stage_params_errors_and_cycle_rollback() -> None:
    a = Stage("a")
    b = Stage("b", depends_on=["a"])
    mgr = DynamicStageManager([a, b])
    with pytest.raises(KeyError, match="missing"):
        mgr.modify_stage_params("missing", timeout_seconds=1.0)
    with pytest.raises(AttributeError, match="Unsupported"):
        mgr.modify_stage_params("a", nonexistent_field=123)
    with pytest.raises(WorkflowCycleError, match="cycle"):
        mgr.modify_stage_params("a", depends_on=["b"])
    assert a.depends_on == []


def test_filter_by_tags_any_all_and_empty() -> None:
    s1 = Stage("s1", tags={"research", "parallel"})
    s2 = Stage("s2", tags={"research"})
    s3 = Stage("s3", tags={"deploy"})
    mgr = DynamicStageManager([s1, s2, s3])
    assert [s.name for s in mgr.filter_by_tags(["research"])] == ["s1", "s2"]
    assert [s.name for s in mgr.filter_by_tags(["research", "parallel"], match_all=True)] == ["s1"]
    assert mgr.filter_by_tags([]) == []


def test_dag_validation_rejects_two_and_three_node_cycles() -> None:
    a = Stage("a", depends_on=["b"])
    b = Stage("b", depends_on=["a"])
    res2 = DynamicStageManager([a, b]).validate_workflow()
    assert res2.is_valid is False
    assert "cycle" in res2.error_message.lower()
    assert len(res2.cycle) >= 3

    x = Stage("x", depends_on=["z"])
    y = Stage("y", depends_on=["x"])
    z = Stage("z", depends_on=["y"])
    mgr3 = DynamicStageManager([x, y, z])
    with pytest.raises(WorkflowCycleError) as exc_info:
        mgr3.resolve_dependencies()
    assert exc_info.value.graph_state


def test_dag_validation_flags_duplicates_and_warns_on_external_dep() -> None:
    dup = DynamicStageManager([Stage("a"), Stage("a")]).validate_workflow()
    assert dup.is_valid is False
    assert "duplicate" in dup.error_message.lower()

    ext = DynamicStageManager([Stage("b", depends_on=["external_done"])]).validate_workflow()
    assert ext.is_valid is True
    assert len(ext.warnings) == 1


def test_topological_sort_and_execution_layers() -> None:
    a = Stage("a")
    b = Stage("b")
    c = Stage("c", depends_on=["a", "b"])
    d = Stage("d", depends_on=["c"])
    mgr = DynamicStageManager([d, c, a, b])
    assert mgr.resolve_dependencies() == [a, b, c, d]
    layers = mgr.get_execution_layers()
    assert layers == [[a, b], [c], [d]]


def test_to_dot_exports_nodes_edges_status_colors_and_branches() -> None:
    mgr = DynamicStageManager([Stage("init"), Stage("gate", depends_on=["init"])])
    dot = mgr.to_dot(
        workflow_id='wf-"1"',
        statuses={"init": "succeeded", "gate": "skipped"},
        branches_taken={"gate": "then"},
    )
    assert 'digraph "wf-\\"1\\""' in dot
    assert '"init" -> "gate";' in dot
    assert "#d4edda" in dot
    assert "#e2e3e5" in dot
    assert "[then]" in dot


def test_stage_empty_name_raises() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        Stage("   ")


def test_dynamic_stage_manager_20_stages_add_and_resolve() -> None:
    mgr = DynamicStageManager([Stage("root")])
    for i in range(1, 20):
        mgr.add_stage(Stage(f"s{i}"), after="root" if i % 2 == 1 else f"s{i - 1}")
    ordered = mgr.resolve_dependencies()
    assert len(ordered) == 20
    assert ordered[0].name == "root"
