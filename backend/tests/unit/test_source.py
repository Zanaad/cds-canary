import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "canary"


def test_no_eval_or_exec():
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            call = isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            assert not (call and node.func.id in {"eval", "exec"}), path


def test_ground_truth_isolation():  # §14: detectors and incidents never see faults
    for path in [*(SRC / "detect").rglob("*.py"), *(SRC / "incidents").rglob("*.py")]:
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
