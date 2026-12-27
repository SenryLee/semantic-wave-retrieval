"""用 v3.1 参考快照与独立构造的边界情境核验执行器。"""

import json
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path

from semwave.execution import verify_claim


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "claims"
FIXTURES = ROOT / "tests" / "fixtures" / "claims.jsonl"


def example(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def cases():
    return map(json.loads, FIXTURES.read_text(encoding="utf-8").splitlines())


class ReferenceCases(unittest.TestCase):
    def test_reference_and_input_order(self):
        records = list(cases())
        self.assertEqual(len(records), 27)
        self.assertEqual(len({json.dumps(r["request"], sort_keys=True) for r in records}), 27)
        for row in records:
            with self.subTest(case=row["case"]):
                request = row["request"]
                original = deepcopy(request)
                result = verify_claim(request)
                self.assertEqual(request, original)
                self.assertEqual(result["status"], row["expected"])
                self.assertEqual(result, row["result"])
                request["rules"].reverse()
                request["facts"].reverse()
                self.assertEqual(verify_claim(request), row["result"])

    def test_examples_match_snapshots(self):
        records = list(cases())
        for name in ("room", "conflict", "partial", "bundles", "amount"):
            with self.subTest(name=name):
                request = example(name)
                expected = [r["result"] for r in records if r["request"] == request]
                self.assertEqual(expected, [verify_claim(request)])

    def test_source_spans(self):
        bank = example("sources")
        law = "sample-laws/法律/中华人民共和国民法典.md"
        text = (ROOT / law).read_text(encoding="utf-8")
        for row in cases():
            request = row["request"]
            for item in request["facts"] + request["rules"]:
                src = item["source"]
                start, end = src["start"], src["end"]
                if src["rev"] == "1":
                    excerpt = bank[src["doc"]]
                    self.assertEqual((start, end), (0, len(excerpt)))
                    if "values" in item:
                        for key, obs in item["values"].items():
                            self.assertIn(f"{key}={obs['value']}{obs['unit']}", excerpt)
                else:
                    self.assertEqual((src["doc"], src["rev"]), (law, "c205f34"))
                    self.assertEqual(text[start:end], "不得超过主合同标的额的百分之二十")

    def test_proofs_are_sufficient_and_minimal(self):
        for row in cases():
            request = row["request"]

            def replay(ids):
                facts = [f for f in request["facts"] if f["id"] in ids]
                return verify_claim({**request, "facts": facts})["status"]

            result = verify_claim(request)
            for side, expected in (("positive", "SUPPORT"), ("negative", "REFUTE")):
                for rule, *ids in result[side]:
                    with self.subTest(case=row["case"], proof=ids):
                        self.assertEqual(result["rules"], [rule])
                        self.assertEqual(replay(ids), expected)
                        for removed in ids:
                            self.assertEqual(replay(set(ids) - {removed}), "UNKNOWN")


class EvidenceSemantics(unittest.TestCase):
    def test_shared_unknown_has_one_value_per_world(self):
        request = example("room")
        request["facts"] = []
        rule = request["rules"][1]
        atom = rule["expr"]["all"][2]
        for op, side in (("any", "positive"), ("all", "negative")):
            rule["expr"] = {op: [atom, {"not": deepcopy(atom)}]}
            result = verify_claim(request)
            self.assertEqual(result[side], [["R2"]])
            self.assertEqual(result["branches"][0]["needs"], [])

    def test_which_missing_values_can_change_the_answer(self):
        # 直接按规则条件核算角色、检修、读数的 24 个完整或部分输入。
        request = example("room")
        maintenance, reading = request["facts"]
        for role, m, x in product((False, True), (0, 1, None), (250, 260, 270, None)):
            with self.subTest(role=role, m=m, x=x):
                request["query"]["actor"] = "甲室值班员" if role else "乙室值班员"
                request["facts"] = []
                for item, key, value in ((maintenance, "m", m), (reading, "x", x)):
                    if value is not None:
                        item["values"][key]["value"] = value
                        request["facts"].append(item)
                blocked = not role or m == 1 or (x is not None and x < 260)
                needs = [] if blocked else [k for k, v in (("m", m), ("x", x)) if v is None]
                expected = "REFUTE" if blocked else "UNKNOWN" if needs else "SUPPORT"
                result = verify_claim(request)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["branches"][0]["needs"], needs)

    def test_conflict_precedes_an_unresolved_branch(self):
        request = example("partial")
        low, edge = request["facts"]
        high = deepcopy(edge)
        high["id"] = "high"
        high["values"]["x"]["value"] = 270
        edge["values"]["m"] = {"value": 0, "unit": "bool"}
        request["facts"] = [high, low, edge]
        result = verify_claim(request)
        self.assertEqual({b["value"] for b in result["branches"]}, {"T", "F", "?"})
        self.assertEqual(result["status"], "CONFLICT")
        self.assertEqual(result["positive"], [["R2", edge["id"]]])
        self.assertEqual(result["negative"], [["R2", low["id"]]])
        self.assertFalse(result["eligible"])

    def test_all_minimal_paths_including_longer_alternatives(self):
        request = example("room")
        m, x = request["facts"]
        record = dict(m, id="Z", values={**m["values"], **x["values"]})
        request["facts"].extend([record, dict(m, id="A")])
        result = verify_claim(request)
        self.assertEqual(result["positive"], [["R2", "Z"], ["R2", "A", "T0"], ["R2", "M", "T0"]])
        self.assertEqual(result["branches"][0]["facts"], ["A", "M", "T0", "Z"])

    def test_smaller_maximal_branch_is_not_outvoted(self):
        request = example("room")
        m, x = request["facts"]
        alternative = deepcopy(x)
        alternative["id"] = "Z"
        alternative["values"]["x"]["value"] = 270
        request["fields"]["scenario"] = {"unit": "bool", "domain": [0, 1]}
        for item in (m, x):
            item["values"]["scenario"] = {"unit": "bool", "value": 0}
        alternative["values"]["scenario"] = {"unit": "bool", "value": 1}
        request["facts"].append(alternative)
        result = verify_claim(request)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["positive"], [["R2", "M", "T0"]])
        self.assertEqual(result["branches"], [
            {"facts": ["Z"], "value": "?", "needs": ["m"]},
            {"facts": ["M", "T0"], "value": "T", "needs": []},
        ])

    def test_mutually_exclusive_records_cannot_be_spliced(self):
        # 同一来源字段不参与表达式，也必须决定整条证据能否与另一条合并。
        request = example("room")
        request["fields"]["scenario"] = {"unit": "bool", "domain": [0, 1]}
        for i, fact in enumerate(request["facts"]):
            fact["values"]["scenario"] = {"unit": "bool", "value": i}
        result = verify_claim(request)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["positive"], [])
        self.assertEqual([b["needs"] for b in result["branches"]], [["x"], ["m"]])

    def test_integer_comparisons_above_float_precision(self):
        request = example("amount")
        d = 2**54
        for offset, op, expected in [(-1, ">", True), (0, "==", True), (1, "<=", True),
                                     (-1, "<", False), (1, ">=", False)]:
            values = {"M": 5 * d + offset, "D": d}
            for fact in request["facts"]:
                for name, observation in fact["values"].items():
                    request["fields"][name]["domain"] = [values[name]]
                    observation["value"] = values[name]
            request["rules"][0]["expr"]["op"] = op
            result = verify_claim(request)
            self.assertEqual(result["status"], "SUPPORT" if expected else "REFUTE")
