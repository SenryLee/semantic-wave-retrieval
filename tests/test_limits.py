"""检查超限不会退化为 UNKNOWN 或只给出部分路径。"""
import unittest
from unittest.mock import patch

from semwave.execution import Limit, verify_claim, verify_json
from semwave.execution import core
from tests.test_execution import EXAMPLES, example


class Limits(unittest.TestCase):
    def test_many_compatible_records(self):
        data = example("room")
        pair = data["facts"]
        # 32 条独立引用给出温度，另 32 条给出检修状态。
        data["facts"] = [dict(pair[i % 2], id=f"w{i}") for i in range(64)]
        result = verify_claim(data)
        self.assertEqual(len(result["branches"]), 1)
        self.assertEqual(len(result["positive"]), 32 * 32)
        data["facts"].append(dict(pair[0], id="extra"))
        with self.assertRaises(Limit):
            verify_claim(data)

    def test_repeated_assignment_returns_distinct_needs(self):
        data = example("room")
        data["fields"]["other"] = {"unit": "bool", "domain": [0, 1]}
        data["facts"] = [
            dict(data["facts"][0], id=str(i), values={"other": {"unit": "bool", "value": i}})
            for i in (0, 1)
        ]
        left, right = verify_claim(data)["branches"]
        self.assertEqual(left["needs"], ["m", "x"])
        self.assertIsNot(left["needs"], right["needs"])

    def test_no_partial_result_on_budget_failure(self):
        for name in ("MAX_BRANCHES", "MAX_WORK", "MAX_WORLDS", "MAX_SUBSETS"):
            with self.subTest(name=name), patch.object(core, name, 1), self.assertRaises(Limit):
                verify_claim(example("conflict"))
        with patch("semwave.execution.MAX_RESULT_BYTES", 50), self.assertRaises(Limit):
            verify_json((EXAMPLES / "conflict.json").read_bytes())
