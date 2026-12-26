"""轨道 2：中文法律条文命题级相位解析与五态冲突检测（v1.1：量界豁免 + 子句级复合极性 + 软融合五态诊断）。"""

import re
from typing import Any, Dict, List, Tuple
import jieba

DOUBLE_NEG_PATTERNS = [
    "不得不", "并非不能", "并非不", "无不", "不得拒绝", "不得拒绝受理",
    "不能不", "非不", "并非无", "无权拒绝",
]

# 数量/期限/比例边界表达（属于数值上下限约束，而非行为规范禁止）
QUANTITY_BOUNDARY_RE = re.compile(
    r"(?:不得|不能|不应|不应当)?(?:少于|超过|低于|高于|晚于|早于|多于|短于|长于|小于|大于)"
    r"|(?:不少于|不超过|不低于|不高于|不晚于|不早于|不多于|不短于|不长于|不小于|不大于)"
)

# 强禁止/规范否定词（已剔除数量边界词，仅保留行为规范禁止/无效/免责类）
STRONG_PROHIBIT_WORDS = [
    "不得", "禁止", "严禁", "不准", "无权", "不予支持", "不予受理",
    "不予保护", "不予登记", "不予认可", "不承担", "不免除", "无效",
    "不发生效力", "不适用", "不享有", "不得对抗", "不得担任", "不得解除",
    "不得转让", "不得出租",
]

WEAK_NEG_WORDS = ["不能", "不应", "不应当", "免除", "免予", "无需", "无须", "不需要", "非经"]

RIGHT_WORDS = ["可以", "有权", "享有", "允许", "准许", "能够", "可向", "可要求", "可请求"]
OBLIGATION_WORDS = ["应当", "必须", "应", "负有", "须", "有义务"]

MODAL_ANCHORS = STRONG_PROHIBIT_WORDS + WEAK_NEG_WORDS + RIGHT_WORDS + OBLIGATION_WORDS

# 真但书/例外模式（排除 “但是应当提前三十日” 这类仅附加程序义务而非反转极性的句式）
TRUE_EXCEPTION_RE = re.compile(
    r"(另有约定的除外|法律另有规定的除外|但有相反证据的除外|但[^，。；]{0,25}除外|除[^，。；]{1,25}外|除外|除非)"
)
CONTRAST_BUT_RE = re.compile(r"(但是|但(?=[是有非除在经约法另因确]))")

CONDITION_WORDS = [
    "如果", "若", "当", "情形下", "情况下", "符合下列条件", "有下列情形之一",
    "经", "同意", "前提", "满足", "达到", "超过", "未满", "逾期", "届满",
]

LEGAL_ROLES = [
    "发包人", "承包人", "分包人", "转包人",
    "出卖人", "买受人", "出租人", "承租人",
    "用人单位", "劳动者", "职工", "雇主",
    "债权人", "债务人", "保证人", "抵押人", "抵押权人", "质权人",
    "公司", "股东", "董事", "监事", "高级管理人员", "法定代表人", "实际控制人", "清算组",
    "原告", "被告", "第三人", "申请人", "被申请人", "上诉人", "被上诉人",
    "侵权人", "被侵权人", "受害人", "行为人", "赔偿义务人", "赔偿权利人",
    "著作权人", "专利权人", "商标权人", "许可人", "被许可人",
    "消费者", "经营者", "电子商务平台经营者", "平台内经营者",
    "检察院", "人民检察院", "人民法院", "行政机关", "律师", "当事人",
    "委托人", "受托人", "赠与人", "受赠人", "借款人", "贷款人", "监护人", "继承人",
]

OPPOSITE_ROLE_PAIRS = [
    ("发包人", "承包人"),
    ("出卖人", "买受人"),
    ("出租人", "承租人"),
    ("用人单位", "劳动者"),
    ("债权人", "债务人"),
    ("原告", "被告"),
    ("申请人", "被申请人"),
    ("侵权人", "被侵权人"),
    ("消费者", "经营者"),
    ("委托人", "受托人"),
    ("借款人", "贷款人"),
    ("赠与人", "受赠人"),
    ("抵押人", "抵押权人"),
    ("许可人", "被许可人"),
    ("电子商务平台经营者", "平台内经营者"),
]

OPPOSITE_ROLE_MAP: Dict[str, str] = {}
for a, b in OPPOSITE_ROLE_PAIRS:
    OPPOSITE_ROLE_MAP[a] = b
    OPPOSITE_ROLE_MAP[b] = a

STOP_TERMS = {
    "的", "了", "和", "与", "或", "或者", "及", "以及", "等", "之", "在", "对",
    "关于", "规定", "依照", "根据", "本法", "前款", "下列", "情形", "情况",
    "可以", "应当", "必须", "不得", "禁止", "不能", "无权", "但是", "除外",
    "什么", "哪些", "如何", "是否", "能否", "可否", "怎么", "怎样", "吗", "呢",
    "之一", "有关", "相关", "其他", "其中", "一般", "特殊", "法律", "法规",
}

PHASE_STATE_LABELS = {
    "consistent": "极性一致",
    "polarity_conflict": "极性反转警告",
    "exception_hit": "但书例外命中",
    "role_conflict": "主体方向提示",
    "condition_hint": "条件前置提示",
    "none": "中性匹配",
}


def mask_quantity_boundaries(text: str) -> str:
    """将“不得少于/不得超过/不少于”等数量期限边界词脱敏，避免误触发规范禁止相位。"""
    return QUANTITY_BOUNDARY_RE.sub("【量界】", text)


def _extract_primary_role_near_modal(clause: str) -> Tuple[str, List[str]]:
    """
    优先提取紧邻情态/核心谓词之前的法律主体角色，避免把前置条件从句中的角色误判为主语。
    例如：“劳动者有下列情形之一的，用人单位不得解除劳动合同” -> primary_role = '用人单位'。
    """
    role_hits = []
    for role in LEGAL_ROLES:
        start = 0
        while True:
            idx = clause.find(role, start)
            if idx < 0:
                break
            role_hits.append((idx, -len(role), role))
            start = idx + 1
    role_hits.sort()
    all_roles: List[str] = []
    for _, _, r in role_hits:
        if r not in all_roles and not any(r in existing for existing in all_roles):
            all_roles.append(r)

    if not all_roles:
        return "", []

    masked = mask_quantity_boundaries(clause)
    modal_pos = -1
    for mw in MODAL_ANCHORS:
        p = masked.rfind(mw)
        if p > modal_pos:
            modal_pos = p

    if modal_pos > 0:
        best_role = ""
        best_dist = 10**9
        for idx, _, r in role_hits:
            if idx < modal_pos:
                dist = modal_pos - (idx + len(r))
                if dist < best_dist:
                    best_dist = dist
                    best_role = r
        if best_role:
            return best_role, all_roles

    return all_roles[0], all_roles


def _extract_action_terms(clause: str) -> List[str]:
    tokens = []
    for tok in jieba.cut(clause):
        tok = tok.strip()
        if len(tok) >= 2 and tok not in STOP_TERMS and tok not in LEGAL_ROLES:
            if not re.match(r"^[0-9一二三四五六七八九十百千万第条款式项]+$", tok):
                tokens.append(tok)
    return list(dict.fromkeys(tokens))[:16]


def _detect_clause_polarity(clause: str) -> Tuple[int, str]:
    """返回 (polarity: +1/-1, modality)，先豁免数量/期限边界词。"""
    cleaned = mask_quantity_boundaries(clause)
    for dn in DOUBLE_NEG_PATTERNS:
        if dn in cleaned:
            return 1, "obligation"
    for w in STRONG_PROHIBIT_WORDS:
        if w in cleaned:
            return -1, "prohibition"
    for w in WEAK_NEG_WORDS:
        if w in cleaned:
            return -1, "negation"
    for w in RIGHT_WORDS:
        if w in cleaned:
            return 1, "right"
    for w in OBLIGATION_WORDS:
        if w in cleaned:
            return 1, "obligation"
    return 1, "neutral"


def _is_true_polarity_exception(main_pol: int, suffix: str) -> bool:
    """判断但书子句是否真正构成极性反转例外（而非附加程序义务如“但是应当提前三十日”）。"""
    if TRUE_EXCEPTION_RE.search(suffix):
        return True
    pol_s, mod_s = _detect_clause_polarity(suffix)
    if pol_s != main_pol:
        return True
    if main_pol == -1 and mod_s == "right":
        return True
    return False


def _emit_segment_propositions(
    seg: str,
    *,
    is_exception: bool = False,
    has_exception: bool = False,
    exception_text: str = "",
    has_condition: bool = False,
    fallback_role: str = "",
    fallback_roles: List[str] | None = None,
    shared_terms: List[str] | None = None,
) -> List[Dict[str, Any]]:
    """
    将单句或主句切分到子句级（按逗号/分号切分），识别同一单句内并存
    「义务/授权子句（+1）」与「禁止/限制子句（-1）」的复合极性，避免粗暴覆盖。
    """
    p_role, all_roles = _extract_primary_role_near_modal(seg)
    if not p_role and fallback_role:
        p_role = fallback_role
    if not all_roles and fallback_roles:
        all_roles = list(fallback_roles)

    seg_terms = _extract_action_terms(seg)
    if shared_terms:
        seg_terms = list(dict.fromkeys(seg_terms + shared_terms))[:18]

    sub_clauses = [c.strip() for c in re.split(r"[，,；;]+", seg) if len(c.strip()) >= 3]
    if len(sub_clauses) <= 1 or is_exception:
        pol, mod = _detect_clause_polarity(seg)
        return [{
            "text": seg[:120],
            "polarity": pol,
            "modality": "exception" if is_exception else mod,
            "is_exception": is_exception,
            "has_exception": has_exception,
            "exception_text": exception_text[:80],
            "has_condition": has_condition or any(cw in seg for cw in CONDITION_WORDS),
            "is_compound_polarity": False,
            "primary_role": p_role,
            "roles": all_roles,
            "action_terms": seg_terms,
        }]

    sub_results = [(sc, *_detect_clause_polarity(sc)) for sc in sub_clauses]
    has_pos = any(p == 1 and m in ("right", "obligation") for _, p, m in sub_results)
    has_neg = any(p == -1 and m in ("prohibition", "negation") for _, p, m in sub_results)
    is_compound = has_pos and has_neg

    if not is_compound:
        pol, mod = _detect_clause_polarity(seg)
        return [{
            "text": seg[:120],
            "polarity": pol,
            "modality": mod,
            "is_exception": False,
            "has_exception": has_exception,
            "exception_text": exception_text[:80],
            "has_condition": has_condition or any(cw in seg for cw in CONDITION_WORDS),
            "is_compound_polarity": False,
            "primary_role": p_role,
            "roles": all_roles,
            "action_terms": seg_terms,
        }]

    # 复合极性句（例如“应当……，不得……”）：按子句分别输出正/负命题，保留全句主题词与主语上下文
    emitted: List[Dict[str, Any]] = []
    for sc, pol, mod in sub_results:
        if mod == "neutral":
            continue
        sc_role, sc_roles = _extract_primary_role_near_modal(sc)
        sc_terms = list(dict.fromkeys(_extract_action_terms(sc) + seg_terms))[:18]
        emitted.append({
            "text": sc[:120],
            "polarity": pol,
            "modality": mod,
            "is_exception": False,
            "has_exception": has_exception,
            "exception_text": exception_text[:80],
            "has_condition": has_condition or any(cw in seg for cw in CONDITION_WORDS),
            "is_compound_polarity": True,
            "primary_role": sc_role or p_role,
            "roles": sc_roles or all_roles,
            "action_terms": sc_terms,
        })
    return emitted


def parse_propositions(text: str, is_query: bool = False) -> List[Dict[str, Any]]:
    """
    将法律条文或查询解析为命题相位列表（支持数量边界豁免与子句级复合极性）。
    """
    if is_query:
        sub_clauses = [c.strip("？?。！! ") for c in re.split(r"[，,；;。！？]+", text) if c.strip("？?。！! ")]
        focus_clause = sub_clauses[-1] if sub_clauses else text
        pol, mod = _detect_clause_polarity(focus_clause)
        if mod == "neutral" and len(sub_clauses) > 1:
            pol, mod = _detect_clause_polarity(text)
        p_role, all_roles = _extract_primary_role_near_modal(focus_clause)
        if not p_role:
            p_role, all_roles = _extract_primary_role_near_modal(text)
        return [{
            "text": text[:120],
            "polarity": pol,
            "modality": mod,
            "is_exception": query_asks_exception(text),
            "has_exception": query_asks_exception(text),
            "exception_text": "",
            "has_condition": any(cw in text for cw in CONDITION_WORDS),
            "is_compound_polarity": False,
            "primary_role": p_role,
            "roles": all_roles,
            "action_terms": _extract_action_terms(text),
        }]

    raw_clauses = [c.strip() for c in re.split(r"[。！？；;\n]+", text) if c.strip()]
    props: List[Dict[str, Any]] = []

    for sent in raw_clauses:
        exc_m = TRUE_EXCEPTION_RE.search(sent) or CONTRAST_BUT_RE.search(sent)
        if exc_m:
            prefix = sent[: exc_m.start()].strip("，,：: ")
            suffix = sent[exc_m.start() :].strip("，,：: ")
            # 前置 “除...外，主句”
            if exc_m.group(0).startswith("除") and exc_m.start() < 5:
                parts = re.split(r"[，,]", sent, maxsplit=1)
                if len(parts) == 2:
                    exc_part, main_part = parts[0].strip(), parts[1].strip()
                    p_role, all_roles = _extract_primary_role_near_modal(main_part)
                    shared_terms = _extract_action_terms(main_part + " " + exc_part)
                    main_props = _emit_segment_propositions(
                        main_part,
                        has_exception=True,
                        exception_text=exc_part,
                        has_condition=any(cw in sent for cw in CONDITION_WORDS),
                        fallback_role=p_role,
                        fallback_roles=all_roles,
                        shared_terms=shared_terms,
                    )
                    props.extend(main_props)
                    main_pol = main_props[0]["polarity"] if main_props else 1
                    props.append({
                        "text": exc_part[:120],
                        "polarity": -main_pol,
                        "modality": "exception",
                        "is_exception": True,
                        "has_exception": True,
                        "exception_text": exc_part[:80],
                        "has_condition": True,
                        "is_compound_polarity": False,
                        "primary_role": p_role,
                        "roles": all_roles,
                        "action_terms": shared_terms,
                    })
                    continue

            pol_main, _ = _detect_clause_polarity(prefix) if prefix else (1, "neutral")
            true_exc = _is_true_polarity_exception(pol_main, suffix)
            p_role, all_roles = _extract_primary_role_near_modal(prefix or sent)
            prefix_terms = _extract_action_terms(prefix) if prefix else []

            if prefix:
                props.extend(
                    _emit_segment_propositions(
                        prefix,
                        has_exception=true_exc,
                        exception_text=suffix if true_exc else "",
                        has_condition=any(cw in prefix for cw in CONDITION_WORDS),
                        fallback_role=p_role,
                        fallback_roles=all_roles,
                    )
                )
            if suffix and true_exc:
                pol_s, _ = _detect_clause_polarity(suffix)
                if "除外" in suffix and prefix:
                    pol_s = -pol_main
                props.append({
                    "text": suffix[:120],
                    "polarity": pol_s,
                    "modality": "exception",
                    "is_exception": True,
                    "has_exception": True,
                    "exception_text": suffix[:80],
                    "has_condition": True,
                    "is_compound_polarity": False,
                    "primary_role": p_role,
                    "roles": all_roles,
                    "action_terms": _extract_action_terms(suffix + " " + prefix),
                })
            elif suffix:
                props.extend(
                    _emit_segment_propositions(
                        suffix,
                        has_condition=True,
                        fallback_role=p_role,
                        fallback_roles=all_roles,
                        shared_terms=prefix_terms,
                    )
                )
        else:
            props.extend(
                _emit_segment_propositions(
                    sent,
                    has_condition=any(cw in sent for cw in CONDITION_WORDS),
                )
            )

    return props


def query_asks_exception(query: str) -> bool:
    return any(w in query for w in ("例外", "但书", "除外", "特殊情况", "豁免", "可以不", "不再"))


def query_is_polarity_sensitive(query: str) -> bool:
    cleaned = mask_quantity_boundaries(query)
    triggers = (
        "不得", "禁止", "无权", "无效", "不承担", "不予", "禁止性",
        "例外", "除外", "但书", "能否", "是否可以", "是否有权", "可否", "可不可以",
    )
    return any(t in cleaned for t in triggers)


def query_has_explicit_prohibition(query: str) -> bool:
    """查询本身明确要求寻找禁止/无效/不得类条款（已豁免数量边界表达）。"""
    cleaned = mask_quantity_boundaries(query)
    return any(w in cleaned for w in ("不得", "禁止", "无权", "无效", "不承担", "不予", "禁止性"))


def evaluate_phase_relation(
    query: str,
    q_props: List[Dict[str, Any]],
    d_props: List[Dict[str, Any]],
) -> Tuple[str, float, str]:
    """
    执行五态相位校验，返回 (state, pi_ph, explanation)。
    state in {'consistent', 'polarity_conflict', 'exception_hit', 'role_conflict', 'condition_hint', 'none'}
    """
    if not q_props or not d_props:
        return "none", 0.0, "无命题对应"

    asks_exc = query_asks_exception(query)
    pol_sensitive = query_is_polarity_sensitive(query)
    explicit_prohibit = query_has_explicit_prohibition(query)

    qp = q_props[0]
    q_terms = set(qp.get("action_terms", []))
    if not q_terms:
        return "none", 0.0, "无查询动作词"

    best_overlap = 0.0
    best_dp = None
    doc_has_true_exc = any(dp.get("is_exception") for dp in d_props)

    for dp in d_props:
        d_terms = set(dp.get("action_terms", []))
        if not d_terms:
            continue
        inter = q_terms & d_terms
        if not inter:
            continue
        score = len(inter) / max(1, min(len(q_terms), len(d_terms)))
        if asks_exc and dp.get("is_exception"):
            score += 0.20
        # 若极性一致，在同等重合度下优先匹配同极性子句
        if dp.get("polarity") == qp.get("polarity"):
            score += 0.05
        if score > best_overlap:
            best_overlap = score
            best_dp = dp

    if best_dp is None or best_overlap < 0.20:
        return "none", 0.0, "作用对象重合度不足"

    q_pol = qp.get("polarity", 1)
    d_pol = best_dp.get("polarity", 1)
    q_role = qp.get("primary_role", "")
    d_role = best_dp.get("primary_role", "")

    # 1. 查询明确询问例外/但书，且文档有真但书
    if asks_exc and doc_has_true_exc:
        return "exception_hit", 0.90, "但书例外命中：条文包含明确例外/除外条款"

    # 2. 极性冲突检测：仅在极性敏感查询且文档中不存在同主题同极性子句时触发
    if pol_sensitive:
        has_matching_same_pol = False
        for alt in d_props:
            if alt.get("polarity") == q_pol:
                d_terms = set(alt.get("action_terms", []))
                inter = q_terms & d_terms
                if d_terms and (len(inter) / max(1, min(len(q_terms), len(d_terms)))) >= 0.20:
                    has_matching_same_pol = True
                    break

        if not has_matching_same_pol and q_pol != d_pol:
            if doc_has_true_exc and not explicit_prohibit:
                return "exception_hit", 0.65, "但书例外命中：主句极性相反但含真但书反转"
            if explicit_prohibit or best_dp.get("modality") in ("prohibition", "right"):
                q_label = "否定/禁止" if q_pol < 0 else "肯定/权利"
                d_label = "否定/禁止" if d_pol < 0 else "肯定/权利"
                return "polarity_conflict", -1.0, f"极性反转警告（查询={q_label}，原文={d_label}）"

    # 3. 角色方向提示：查询指定核心主体，文档主语恰好是其对立角色且无查询主体主句
    if q_role and d_role and q_role != d_role:
        if OPPOSITE_ROLE_MAP.get(q_role) == d_role:
            if not any(alt.get("primary_role") == q_role for alt in d_props):
                return "role_conflict", -0.55, f"主体方向提示（查询={q_role}，原文主语={d_role}）"

    # 4. 极性一致 vs 条件前置提示
    if q_pol == d_pol:
        if best_dp.get("has_condition") and best_dp.get("modality") == "neutral":
            return "condition_hint", 0.30, "条件前置提示：条文含适用条件或期限前提"
        return "consistent", 1.0, "极性一致：规范极性与主体方向吻合"

    if best_dp.get("has_condition"):
        return "condition_hint", 0.20, "条件前置提示：条文含前置条件约束"

    return "none", 0.0, "中性匹配"
