"""已解析的单条命题核验。调用方负责解释、来源校验和范围完整性。"""

import json

from .contracts import MAX_INPUT_BYTES, Invalid, Limit, loads, validate, validate_result
from .core import verify_claim

MAX_RESULT_BYTES = 4_194_304

__all__ = ["verify_claim", "verify_json", "loads", "validate", "validate_result", "Invalid", "Limit"]


def verify_json(raw: bytes) -> dict:
    """CLI 和 HTTP 共享的严格入口，保留重复键、数值精度和字节长度检查。"""
    if len(raw) > MAX_INPUT_BYTES:
        raise Limit("输入长度超限")
    try:
        data = loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise Invalid("请求必须采用 UTF-8 编码") from exc
    report = verify_claim(data)
    # 同一长标识会在许多路径中出现。流式计数，避免先分配整份超大 JSON。
    remaining = MAX_RESULT_BYTES
    for chunk in json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).iterencode(report):
        remaining -= len(chunk.encode("utf-8"))
        if remaining < 0:
            raise Limit("核验结果超限")
    return report
