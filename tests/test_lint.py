"""作りの決まり。"""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def test_no_network_no_ai_no_process():
    for p in SRC.rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            assert not {x.split(".")[0] for x in names} & {"socket", "urllib", "http", "requests", "subprocess", "anthropic", "ssl"}, p.name


def test_no_rates_or_accounts_in_code():
    text = "".join(p.read_text(encoding="utf-8") for p in SRC.rglob("*.py"))
    assert not re.search(r"消耗品費|旅費交通費|会議費|課税仕入|2027-04-01", text)


def test_no_float_arithmetic():
    for p in SRC.rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            assert not (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and p.name in ("reading.py",)), p.name
            assert not (isinstance(n, ast.Constant) and isinstance(n.value, float) and p.name != "runlog.py"), p.name
