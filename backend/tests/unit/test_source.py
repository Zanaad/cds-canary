import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "canary"


def test_no_eval_or_exec():
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            call = isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            assert not (call and node.func.id in {"eval", "exec"}), path


def test_ground_truth_isolation():  # §14: detectors, incidents and triage never see faults
    ai = [p for p in (SRC / "ai").glob("*.py") if p.name != "train.py"]
    for path in [
        *(SRC / "detect").rglob("*.py"),
        *(SRC / "incidents").rglob("*.py"),
        *ai,
    ]:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert "faults" not in (node.module or ""), path
                assert "FaultSpec" not in {a.name for a in node.names}, path
            name = (
                node.attr
                if isinstance(node, ast.Attribute)
                else getattr(node, "id", None)
            )
            assert name not in {"fault_tags", "FaultSpec", "faults"}, path
