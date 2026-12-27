"""v3.1 F04–F10。对已绑定主体的一个命题做有限域精确核验。"""

import operator
from itertools import combinations, product
from math import prod
from typing import Callable, Iterator

from .contracts import Limit, validate

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq}

# 限制单次请求的组合爆炸。任何预算耗尽都中止整次求值，禁止截断反证。
MAX_FACTS = 64
MAX_BRANCHES = 2048
MAX_WORLDS = 200_000
MAX_WORK = 5_000_000
MAX_SUBSETS = 50_000


def _visible(row: dict, query: dict) -> bool:
    def inside(t, period):
        start, end = period
        return start <= t and (end is None or t < end)

    return (row["scope"] == query["scope"]
            and inside(query["valid"], row["valid"])
            and inside(query["asof"], row["known"]))


def _compile(expr: dict, actor: str, fields: set[str]) -> tuple[Callable[[dict], bool], int]:
    """只编译已校验的节点。返回单个完整赋值上的谓词和静态工作量估计。"""
    if "actor" in expr:
        matches = expr["actor"] == actor
        return (lambda world: matches), 1
    if "terms" in expr:
        terms = tuple(expr["terms"].items())
        fields.update(expr["terms"])
        compare, rhs = OPS[expr["op"]], expr["rhs"]

        def atom(world):
            return compare(sum(c * world[k] for k, c in terms), rhs)

        return atom, 1 + len(terms)
    if "not" in expr:
        child, cost = _compile(expr["not"], actor, fields)
        return (lambda world: not child(world)), cost + 1
    key = "all" if "all" in expr else "any"
    combine = all if key == "all" else any
    parts = [_compile(child, actor, fields) for child in expr[key]]
    return (lambda world: combine(f(world) for f, _ in parts)), 1 + sum(c for _, c in parts)


def _branches(facts: dict) -> Iterator[tuple[str, ...]]:
    """整条记录为一个顶点。用带枢轴的 Bron–Kerbosch 枚举相容图的所有极大团。"""
    neighbors = {key: set() for key in facts}
    for i, j in combinations(facts, 2):
        a, b = facts[i], facts[j]
        if all(a[k] == b[k] for k in a.keys() & b.keys()):
            neighbors[i].add(j)
            neighbors[j].add(i)

    def visit(group, candidates, excluded):
        if not candidates and not excluded:
            yield tuple(sorted(group))
            return
        pivot = max(candidates | excluded, key=lambda v: (len(candidates & neighbors[v]), v))
        for v in sorted(candidates - neighbors[pivot]):
            yield from visit(group + (v,), candidates & neighbors[v], excluded & neighbors[v])
            candidates.remove(v)
            excluded.add(v)

    yield from visit((), set(facts), set())


class _Evaluator:
    """缓存同一部分赋值的结果。缓存的寿命只覆盖一次调用。"""

    def __init__(self, data, expr, facts):
        names = set()
        self.holds, self.cost = _compile(expr, data["query"]["actor"], names)
        self.domains = {k: data["fields"][k]["domain"] for k in sorted(names)}
        # 相容性已单独按全部字段检查，求值和证明只需投影到表达式读取的字段。
        self.values = {i: {k: v for k, v in row.items() if k in names}
                       for i, row in facts.items()}
        self.remaining = MAX_WORK
        self.cache = {}
        self.visited = set()
        self.proofs = {"T": set(), "F": set()}

    def classify(self, group: tuple) -> tuple[str, tuple[str, ...]]:
        # 即使命中缓存，大量重复记录也会消耗合并和比较时间。
        self.remaining -= 1 + sum(len(self.values[i]) for i in group)
        if self.remaining < 0:
            raise Limit("证据合并超限")
        fixed = {}
        for record in group:
            fixed.update(self.values[record])
        key = tuple(sorted(fixed.items()))
        if key in self.cache:
            return self.cache[key]
        free = [k for k in self.domains if k not in fixed]
        domains = [self.domains[k] for k in free]
        size = prod(map(len, domains))
        self.remaining -= size * self.cost
        if size > MAX_WORLDS or self.remaining < 0 or len(self.cache) >= MAX_SUBSETS:
            raise Limit("情境补全或表达式求值超限")

        # 同一字段在所有子表达式中共享同一个值。空积也有一个赋值。
        outcomes = bytes(self.holds({**fixed, **dict(zip(free, values))})
                         for values in product(*domains))
        needs = []
        if 0 not in outcomes:
            sign = "T"
        elif 1 not in outcomes:
            sign = "F"
        else:
            sign = "?"
            # product 最右列变化最快。固定其他列，只移动一格时若有翻转，
            # 此列就需要补查。沿每列比较相邻值足以检测任意两值的不同。
            stride = size
            for name, domain in zip(free, domains):
                block = stride
                stride //= len(domain)
                if len(domain) > 1 and any(
                    outcomes[i:i + block - stride] != outcomes[i + stride:i + block]
                    for i in range(0, size, block)
                ):
                    needs.append(name)
        self.cache[key] = (sign, tuple(needs))
        return self.cache[key]

    def collect_proofs(self, branch: tuple, sign: str) -> None:
        """先逐项删证得到一个最小证明。其他最小证明必然少用该证明的至少一项。"""
        pending = [tuple(i for i in branch if self.values[i])]
        while pending:
            group = pending.pop()
            if group in self.visited:
                continue
            if len(self.visited) >= MAX_SUBSETS:
                raise Limit("最小证明搜索超限")
            self.visited.add(group)
            if self.classify(group)[0] != sign:
                continue
            proof = group
            for record in group:
                smaller = tuple(i for i in proof if i != record)
                if self.classify(smaller)[0] == sign:
                    proof = smaller
            self.proofs[sign].add(proof)
            for record in proof:
                subset = tuple(i for i in group if i != record)
                if subset not in self.visited:
                    pending.append(subset)


def _order(ids):
    return len(ids), ids


def verify_claim(data: dict) -> dict:
    """核验一份 v3.1 请求。非法输入抛 Invalid，资源不足抛 Limit。"""
    validate(data)
    q = data["query"]
    rules = [r for r in data["rules"] if r["rule"] == q["rule"] and _visible(r, q)]
    facts = {
        r["id"]: {k: item["value"] for k, item in r["values"].items()}
        for r in data["facts"] if _visible(r, q)
    }
    out = {
        "spec": "3.1", "status": "UNKNOWN", "reason": "OPEN",
        "rules": sorted(r["id"] for r in rules), "active": sorted(facts),
        "branches": [], "positive": [], "negative": [], "eligible": False,
    }
    if len(rules) != 1:
        out["reason"] = "MULTI_VERSION" if rules else "NO_VERSION"
        return out
    if len(facts) > MAX_FACTS:
        raise Limit("有效事实数超限")

    rule = rules[0]
    evaluator = _Evaluator(data, rule["expr"], facts)
    for branch in _branches(facts):
        if len(out["branches"]) >= MAX_BRANCHES:
            raise Limit("相容分支数超限")
        sign, needs = evaluator.classify(branch)
        out["branches"].append({"facts": list(branch), "value": sign, "needs": list(needs)})
        # 充分证明加入相容材料后仍然充分，故未定分支中不可能有充分子集。
        if sign != "?":
            evaluator.collect_proofs(branch, sign)

    out["branches"].sort(key=lambda b: _order(b["facts"]))
    for side, label in [("positive", "T"), ("negative", "F")]:
        out[side] = [[rule["id"], *ids] for ids in sorted(evaluator.proofs[label], key=_order)]

    signs = {b["value"] for b in out["branches"]}
    if {"T", "F"} <= signs:
        out.update(status="CONFLICT", reason="OPPOSED")
    elif "?" not in signs:
        out.update(status="SUPPORT" if "T" in signs else "REFUTE",
                   reason="UNANIMOUS", eligible=q["complete"])
    return out
