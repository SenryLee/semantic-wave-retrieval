"""v3.1 的严格解码、结构约束和跨记录约束。"""

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from semwave.execution.contracts import (
    MAX_DEPTH,
    MAX_INPUT_BYTES,
    MAX_NODES,
    Invalid,
    Limit,
    loads,
    validate,
    validate_result,
)


ROOT = Path(__file__).resolve().parents[1]
ROOM = ROOT / "examples" / "claims" / "room.json"


class Decoding(unittest.TestCase):
    def test_strict_json(self):
        for text in (
            "[]", "{", '{"x":1}{}', '{"n":{"x":1,"\\u0078":2}}',
            '{"n":1.0}', '{"n":1e1}', '{"n":NaN}', '{"n":Infinity}', '{"n":-Infinity}',
            '{"n":"\\ud800"}',
        ):
            with self.subTest(text=text), self.assertRaises(Invalid):
                loads(text)
        self.assertEqual(loads('{"数值":9007199254740993}'), {"数值": 9007199254740993})

    def test_encoded_size_depth_and_node_budget(self):
        self.assertEqual(loads("{}" + " " * (MAX_INPUT_BYTES - 2)), {})
        with self.assertRaises(Limit):
            loads('{"x":"' + "中" * (MAX_INPUT_BYTES // 3) + '"}')
        for depth in (MAX_DEPTH, 2000):
            with self.subTest(depth=depth), self.assertRaises(Limit):
                loads('{"n":' + "[" * depth + "0" + "]" * depth + "}")
        with self.assertRaises(Limit):
            validate({"items": [0] * MAX_NODES})
        cycle = {}
        cycle["self"] = cycle
        with self.assertRaises(Limit):
            validate(cycle)


class Contracts(unittest.TestCase):
    def test_schemas_and_fixture_results(self):
        for name in ("request", "result"):
            path = ROOT / "semwave" / "execution" / "schemas" / f"{name}.schema.json"
            Draft202012Validator.check_schema(json.loads(path.read_text(encoding="utf-8")))
        fixture = ROOT / "tests" / "fixtures" / "claims.jsonl"
        for line in fixture.read_text(encoding="utf-8").splitlines():
            validate_result(json.loads(line)["result"])
        with self.assertRaises(Invalid):
            validate_result({})

    def test_invalid_request(self):
        # 包括在查询日已不可用的旧版规则，不能因时间过滤略过输入检查。
        atom = ("rules", 0, "expr", "all", 2)
        cases = [
            (("spec",), "3.0"),
            (("query", "actor"), "甲室\n"),
            (("query", "asof"), True),
            (("query", "valid"), 10.0),
            (("query", "complete"), 1),
            (("query", "extra"), 1),
            (("fields", 1), {}),
            (("fields", "m", "domain"), [0]),
            (("fields", "m", "domain"), [0, 1, 1]),
            (("fields", "m", "domain"), [False, True]),
            (("fields", "x", "domain"), []),
            (("rules", 0, "valid"), [1, 1]),
            (("rules", 0, "source", "end"), 0),
            (("rules", 0, "source", "start"), 1000),
            (("rules", 0, "expr"), {"all": []}),
            (("rules", 0, "expr"), {"actor": "甲", "any": [{"actor": "乙"}]}),
            (("rules", 0, "expr"), {"not": None}),
            (atom + ("terms",), {"x": 0}),
            (atom + ("terms",), {"z": 1}),
            (atom + ("unit",), "person"),
            (atom + ("op",), "="),
            (("facts", 0, "id"), "R2"),
            (("facts", 1, "id"), "M"),
            (("facts", 0, "known"), [2, 1]),
            (("facts", 0, "values"), {}),
            (("facts", 0, "values", "m", "value"), 2),
            (("facts", 1, "values", "x", "unit"), "fen"),
            (("facts", 1, "values", "z"), {"value": 0, "unit": "bool"}),
            (("facts", 1, "expr"), {"actor": "甲"}),
        ]
        for path, value in cases:
            request = loads(ROOM.read_text(encoding="utf-8"))
            node = request
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path, value=value), self.assertRaises(Invalid):
                validate(request)

    def test_maximum_valid_depth(self):
        request = loads(ROOM.read_text(encoding="utf-8"))
        expr = {"actor": "甲"}
        # 根对象、规则数组、记录、表达式、主体值的深度依次为 0 到 4。
        for _ in range(MAX_DEPTH - 4):
            expr = {"not": expr}
        request["rules"][0]["expr"] = expr
        validate(request)
        request["rules"][0]["expr"] = {"not": expr}
        with self.assertRaises(Limit):
            validate(request)
