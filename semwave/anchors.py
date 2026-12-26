"""轨道 4：精准锚点抽取与规范化（法规名、条文号、期限、比例、金额）。"""

import re
from typing import List, Set, Tuple

CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn_to_int(s: str) -> int:
    """将中文数字或阿拉伯数字字符串转为整数。"""
    s = s.strip()
    if s.isdigit():
        return int(s)
    total = 0
    section = 0
    num = 0
    for ch in s:
        if ch in CN_DIGITS:
            num = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            if unit == 10000:
                section = (section + (num if num else 0)) * unit
                total += section
                section = 0
                num = 0
            else:
                if num == 0 and unit == 10:
                    num = 1
                section += num * unit
                num = 0
    return total + section + num


def normalize_law_name(raw: str) -> str:
    """去掉前缀与修订年份，得到法规规范简称。"""
    name = raw.strip().strip("《》")
    name = re.sub(r"[（(][^）)]*(?:修订|修正|试行|年|通过)[^）)]*[）)]", "", name)
    name = re.sub(r"^中华人民共和国", "", name)
    return name.strip()


KNOWN_LAW_ALIASES = [
    "民法典", "刑法", "公司法", "劳动法", "劳动合同法", "民事诉讼法",
    "刑事诉讼法", "行政诉讼法", "行政处罚法", "行政复议法", "企业破产法",
    "著作权法", "专利法", "商标法", "电子商务法", "仲裁法", "律师法",
    "水法", "监狱法", "网络安全法", "突发事件应对法", "消费者权益保护法",
    "招标投标法", "建筑法", "反不正当竞争法", "反垄断法", "数据安全法",
    "个人信息保护法", "检察公益诉讼法", "注册会计师法", "药品管理法",
    "专利法实施细则", "商标法实施条例", "药品管理法实施条例",
    "生态环境侵权", "民间借贷", "建设工程施工合同", "人身损害赔偿",
    "市场监督管理所条例", "电力安全事故", "集成电路布图设计保护条例",
    "风景名胜区条例", "退役军人就业创业促进条例", "社会团体登记管理条例",
    "行政法规制定程序条例", "森林病虫害防治条例", "水库大坝安全管理条例",
    "植物检疫条例", "国营企业劳动争议处理暂行规定",
]

ARTICLE_RE = re.compile(
    r"第([一二三四五六七八九十百千万零〇0-9]+)条(?:之([一二三四五六七八九十0-9]+))?"
)
BOOK_RE = re.compile(r"《([^《》]{2,40})》")
PERCENT_CN_RE = re.compile(r"百分之([一二三四五六七八九十百零〇0-9]+(?:点[一二三四五六七八九十零〇0-9]+)?)")
PERCENT_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
PERMILLE_RE = re.compile(r"(千|万)分之([一二三四五六七八九十百零〇0-9]+)")
DURATION_RE = re.compile(
    r"([一二三四五六七八九十百千万零〇0-9]+)\s*(个?工作日|个?月|年|日|天|小时)"
)
AMOUNT_RE = re.compile(
    r"([一二三四五六七八九十百千万零〇0-9]+(?:\.\d+)?)\s*(亿元|万元|千元|元)"
)
MULTIPLE_RE = re.compile(r"([一二三四五六七八九十百零〇0-9]+)倍")


def extract_anchors(text: str, law_title: str = "", article_no: str = "") -> List[Tuple[str, float]]:
    """抽取规范化锚点列表，每项为 (anchor_key, weight)。"""
    found: dict[str, float] = {}

    def add(key: str, weight: float) -> None:
        if key and (key not in found or weight > found[key]):
            found[key] = weight

    if law_title:
        norm_title = normalize_law_name(law_title)
        if norm_title:
            add(f"LAW:{norm_title}", 1.8)
        for alias in KNOWN_LAW_ALIASES:
            if alias in law_title:
                add(f"LAW:{alias}", 1.6)

    if article_no:
        m = ARTICLE_RE.search(article_no)
        if m:
            num = cn_to_int(m.group(1))
            sub = f"_{cn_to_int(m.group(2))}" if m.group(2) else ""
            if num > 0:
                add(f"ART:{num}{sub}", 2.2)

    for m in BOOK_RE.finditer(text):
        norm = normalize_law_name(m.group(1))
        if norm:
            add(f"LAW:{norm}", 1.6)
        for alias in KNOWN_LAW_ALIASES:
            if alias in m.group(1):
                add(f"LAW:{alias}", 1.5)

    for alias in KNOWN_LAW_ALIASES:
        if alias in text:
            add(f"LAW:{alias}", 1.5)

    for m in ARTICLE_RE.finditer(text):
        num = cn_to_int(m.group(1))
        sub = f"_{cn_to_int(m.group(2))}" if m.group(2) else ""
        if num > 0:
            add(f"ART:{num}{sub}", 2.0)

    for m in PERCENT_CN_RE.finditer(text):
        val = m.group(1)
        if "点" not in val:
            n = cn_to_int(val)
            if n > 0:
                add(f"PCT:{n}%", 1.8)
        else:
            add(f"PCT:{val}%", 1.6)

    for m in PERCENT_NUM_RE.finditer(text):
        val = m.group(1).rstrip("0").rstrip(".")
        add(f"PCT:{val}%", 1.8)

    for m in PERMILLE_RE.finditer(text):
        unit = m.group(1)
        n = cn_to_int(m.group(2))
        if n > 0:
            add(f"PERM:{unit}分之{n}", 1.8)

    for m in DURATION_RE.finditer(text):
        n = cn_to_int(m.group(1))
        unit = m.group(2).replace("个", "").replace("天", "日")
        if 0 < n <= 10000:
            add(f"DUR:{n}{unit}", 1.5)

    unit_mul = {"元": 1, "千元": 1000, "万元": 10000, "亿元": 100000000}
    for m in AMOUNT_RE.finditer(text):
        raw_num = m.group(1)
        unit = m.group(2)
        try:
            val = float(raw_num) if re.match(r"^\d+(\.\d+)?$", raw_num) else float(cn_to_int(raw_num))
            if val > 0:
                yuan = int(round(val * unit_mul[unit]))
                add(f"AMT:{yuan}元", 1.6)
        except Exception:
            pass

    for m in MULTIPLE_RE.finditer(text):
        n = cn_to_int(m.group(1))
        if 0 < n <= 100:
            add(f"MUL:{n}倍", 1.4)

    return sorted(found.items(), key=lambda x: -x[1])


def anchor_keys(anchors: List[Tuple[str, float]]) -> Set[str]:
    return {k for k, _ in anchors}
