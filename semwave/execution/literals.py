"""v3.1 F03、F11。只转换已确认作用域的完整短语，调用方保留原文位置。"""

import re
from fractions import Fraction


_NUMBER = r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?"
_FEN = {"万元": 1_000_000, "元": 100, "分": 1}
_COMPARISONS = {
    "达到或超过": ">=",
    "不低于": ">=",
    "高于": ">",
    "超过": ">",
    "不超过": "<=",
    "低于": "<",
    "恰好": "==",
}


def _ticks(number: str, scale: int) -> int:
    value = Fraction(number) * scale
    if value.denominator != 1:
        raise ValueError("当前整数刻度无法精确表示该值")
    return value.numerator


def amount(text: str) -> int:
    """将非负金额换算成分，禁止舍入。"""
    match = re.fullmatch(f"({_NUMBER})({'|'.join(_FEN)})", text)
    if not match:
        raise ValueError("不支持的金额格式")
    return _ticks(match[1], _FEN[match[2]])


def percent(text: str) -> Fraction:
    """解析数字百分比。中文写法仅支持 A03 已核对的原文。"""
    if text == "百分之二十":
        return Fraction(1, 5)
    match = re.fullmatch(f"({_NUMBER})[%％]", text)
    if not match:
        raise ValueError("不支持的比例格式")
    return Fraction(match[1]) / 100


def exceeds_limit(rate: str) -> dict:
    """编译 D/M > p/q。调用方须确保金额同币种、同合同，且 M > 0、D >= 0。"""
    ratio = percent(rate)
    terms = {"D": ratio.denominator}
    if ratio.numerator:  # v3.1 的线性项禁止零系数
        terms["M"] = -ratio.numerator
    return {"terms": terms, "unit": "fen", "op": ">", "rhs": 0}


def temperature(text: str) -> dict:
    """将字段 x 的温度条件编译为以十分之一摄氏度为单位的比较节点。"""
    match = re.fullmatch(f"({'|'.join(_COMPARISONS)})(-?{_NUMBER})℃", text)
    if not match:
        raise ValueError("不支持的温度条件")
    return {
        "terms": {"x": 1},
        "unit": "dC",
        "op": _COMPARISONS[match[1]],
        "rhs": _ticks(match[2], 10),
    }
