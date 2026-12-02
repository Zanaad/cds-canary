import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "canary"


def test_no_eval_or_exec():
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            call = isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            assert not (call and node.func.id in {"eval", "exec"}), path
