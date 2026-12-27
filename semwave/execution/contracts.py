"""语义执行 v3.1 的严格 JSON 入口、结构与跨字段校验。"""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

MAX_INPUT_BYTES = 1_048_576
MAX_DEPTH = 40
MAX_NODES = 100_000


class Invalid(ValueError):
    """请求不符合协议。此错误不能当成缺少证据。"""


class Limit(ValueError):
    """请求或执行超出当前实现的资源预算。"""


def _validator(name: str) -> Draft202012Validator:
    path = Path(__file__).with_name("schemas") / f"{name}.schema.json"
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


_REQUEST = _validator("request")
_RESULT = _validator("result")


def _unique(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Invalid("JSON 对象中有重复键")
    return obj


def _bad_number(token: str) -> None:
    raise Invalid("仅支持整数刻度，禁止小数、指数记法和非有限数")


def _utf8_size(text: str) -> int:
    if len(text) > MAX_INPUT_BYTES:
        raise Limit("输入长度超限")
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise Invalid("字符串含有非法 Unicode 字符") from exc


def _check_tree(data: dict) -> None:
    """在递归运行 JSON Schema 前检查预算，同时覆盖直接传入 Python 对象的场景。"""
    if type(data) is not dict:
        raise Invalid("顶层必须是 JSON 对象")

    nodes = size = 0

    def visit(value: Any, depth: int) -> None:
        nonlocal nodes, size
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise Limit("JSON 嵌套深度或节点数超限")
        if type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise Invalid("JSON 对象的键必须是字符串")
                size += _utf8_size(key)
                visit(item, depth + 1)
        elif type(value) is list:
            for item in value:
                visit(item, depth + 1)
        elif type(value) is str:
            size += _utf8_size(value)
        elif type(value) not in (int, bool, type(None)):
            # JSON Schema 将 1.0 也视为整数，执行协议要求精确的整数字面量。
            raise Invalid("仅支持 JSON 原生类型和整数刻度")
        if size > MAX_INPUT_BYTES:
            raise Limit("JSON 字符串总长度超限")

    visit(data, 0)


def loads(text: str) -> dict:
    """严格解码。请求字段和单位由 validate 在执行前统一校验。"""
    if type(text) is not str:
        raise Invalid("需要 UTF-8 解码后的 JSON 字符串")
    if _utf8_size(text) > MAX_INPUT_BYTES:
        raise Limit("输入长度超限")
    try:
        data = json.loads(
            text, object_pairs_hook=_unique, parse_float=_bad_number, parse_constant=_bad_number
        )
    except json.JSONDecodeError as exc:
        raise Invalid(f"JSON 语法错误，第 {exc.lineno} 行第 {exc.colno} 列") from exc
    except Invalid:
        raise
    except RecursionError as exc:
        raise Limit("JSON 嵌套深度超限") from exc
    except ValueError as exc:
        # CPython 对超长整数的十进制转换设有上限。
        raise Limit("整数长度超限") from exc
    _check_tree(data)
    return data


def _validate_schema(data: dict, validator: Draft202012Validator) -> None:
    error = next(validator.iter_errors(data), None)
    if error is not None:
        raise Invalid(f"{error.json_path[:120]} {error.message[:180]}")


def _check_expression(expr: dict, fields: dict, path: str) -> None:
    if "terms" in expr:
        for name in expr["terms"]:
            if name not in fields or fields[name]["unit"] != expr["unit"]:
                raise Invalid(f"{path}.terms 引用未声明的字段或单位不一致")
    elif "not" in expr:
        _check_expression(expr["not"], fields, path + ".not")
    elif "actor" not in expr:
        op = "all" if "all" in expr else "any"
        for i, child in enumerate(expr[op]):
            _check_expression(child, fields, f"{path}.{op}[{i}]")


def validate(data: dict) -> None:
    """验证整个请求，包含当前不可见的规则与事实。来源真实性由调用方核验。"""
    _check_tree(data)
    _validate_schema(data, _REQUEST)
    fields = data["fields"]
    domains = {name: set(field["domain"]) for name, field in fields.items()}
    for name, field in fields.items():
        if field["unit"] == "bool" and domains[name] != {0, 1}:
            raise Invalid("布尔字段的值域必须恰为 0 和 1")

    seen = set()
    for kind in ("rules", "facts"):
        for i, record in enumerate(data[kind]):
            path = f"$.{kind}[{i}]"
            if record["id"] in seen:
                raise Invalid(f"{path}.id 与其他规则或事实重复")
            seen.add(record["id"])
            for key in ("valid", "known"):
                start, end = record[key]
                if end is not None and start >= end:
                    raise Invalid(f"{path}.{key} 必须是非空的左闭右开区间")
            source = record["source"]
            if source["start"] >= source["end"]:
                raise Invalid(f"{path}.source 必须标明非空的原文范围")
            if kind == "rules":
                _check_expression(record["expr"], fields, path + ".expr")
                continue
            for name, item in record["values"].items():
                if name not in fields or item["unit"] != fields[name]["unit"]:
                    raise Invalid(f"{path}.values 引用未声明的字段或单位不一致")
                if item["value"] not in domains[name]:
                    raise Invalid(f"{path}.values 超出字段的声明值域")


def validate_result(data: dict) -> None:
    """按结果协议校验输出结构。结论和证据路径的正确性另由独立样例验证。"""
    _validate_schema(data, _RESULT)
