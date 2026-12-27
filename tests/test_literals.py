import json
import unittest
from fractions import Fraction
from pathlib import Path

from semwave.execution.literals import amount, exceeds_limit, percent, temperature


ROOT = Path(__file__).resolve().parents[1]


class LiteralTests(unittest.TestCase):
    def test_exact_fen(self):
        self.assertEqual(amount("100万元"), 100_000_000)
        self.assertEqual(amount("0.000001万元"), 1)
        self.assertEqual(amount("0.010元"), amount("1分"))
        self.assertEqual(amount("90071992547409.93元"), 9_007_199_254_740_993)

    def test_ratios(self):
        for text in ("20%", "20.00%", "20％", "百分之二十"):
            with self.subTest(text=text):
                self.assertEqual(percent(text), Fraction(1, 5))
                self.assertEqual(exceeds_limit(text)["terms"], {"D": 5, "M": -1})
        self.assertEqual(percent("100%"), 1)
        self.assertEqual(exceeds_limit("0%")["terms"], {"D": 1})
        self.assertEqual(exceeds_limit("12.5%")["terms"], {"D": 8, "M": -1})

    def test_deposit_source_and_one_cent_boundary(self):
        request = json.loads((ROOT / "examples/claims/amount.json").read_text(encoding="utf-8"))
        rule = request["rules"][0]
        source = rule["source"]
        law = (ROOT / source["doc"]).read_text(encoding="utf-8")
        excerpt = law[source["start"]:source["end"]]
        self.assertEqual(excerpt, "不得超过主合同标的额的百分之二十")
        expr = exceeds_limit(excerpt.removeprefix("不得超过主合同标的额的"))
        self.assertEqual(expr, rule["expr"])
        terms = expr["terms"]
        for text, expected in (("199999.99元", -5), ("200000元", 0), ("200000.01元", 5)):
            with self.subTest(text=text):
                delta = terms["D"] * amount(text) + terms["M"] * amount("100万元")
                self.assertEqual(delta, expected)

    def test_temperature_boundaries(self):
        for word, op in (
            ("达到或超过", ">="), ("不低于", ">="),
            ("高于", ">"), ("超过", ">"),
            ("不超过", "<="), ("低于", "<"), ("恰好", "=="),
        ):
            with self.subTest(word=word):
                self.assertEqual(
                    temperature(word + "-1.2℃"),
                    {"terms": {"x": 1}, "unit": "dC", "op": op, "rhs": -12},
                )

    def test_reject_rounding_and_partial_matches(self):
        for parse, invalid in (
            (amount, ("0.001元", "0.1分", "一万元", "-1元", "1e3元", "100元以上")),
            (percent, ("百分之二", "20", "20 %", "比例20%")),
            (temperature, ("并非超过26℃", "超过26.01℃", "超过26℃以上", "超过 26℃")),
        ):
            for text in invalid:
                with self.subTest(text=text), self.assertRaises(ValueError):
                    parse(text)
