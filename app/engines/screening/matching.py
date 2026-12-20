"""Explainable fuzzy name matching for sanctions / watchlist screening (pure Python).

Pipeline: Unicode normalisation -> case folding -> punctuation removal ->
legal-form / honorific stripping -> token blocking -> Jaro-Winkler on the
token-sorted string and on individual tokens.  Scores are similarity
measures in [0, 1]; a score above the threshold is a POTENTIAL match that
requires human review.  A "no potential match" outcome is not a clearance.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

LEGAL_FORMS = {
    "LTD", "LIMITED", "LLC", "L.L.C", "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "SA", "S.A",
    "AG", "GMBH", "PLC", "JSC", "OJSC", "CJSC", "PJSC", "LLP", "LP", "FZE", "FZCO", "BV", "NV", "SRL", "SPA",
    "OOO", "ZAO", "OAO", "PTE", "PTY", "SDN", "BHD", "SAS", "KG", "AB", "AS", "OY", "THE",
}
HONORIFICS = {"MR", "MRS", "MS", "MISS", "DR", "PROF", "SIR", "HAJI", "SHEIKH", "GEN", "COL", "CAPT"}
_PUNCT = re.compile(r"[^A-Z0-9 ]+")


def normalize(name: str, strip_legal: bool = True) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).upper()
    s = _PUNCT.sub(" ", s.replace("&", " AND "))
    toks = [t for t in s.split() if t]
    toks = [t for t in toks if t not in HONORIFICS]
    if strip_legal:
        stripped = [t for t in toks if t not in LEGAL_FORMS]
        toks = stripped or toks
    return " ".join(toks)


def jaro_winkler(a: str, b: str, p: float = 0.1) -> float:
    if a == b:
        return 1.0 if a else 0.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    dist = max(la, lb) // 2 - 1
    ma, mb = [False] * la, [False] * lb
    matches = 0
    for i in range(la):
        lo, hi = max(0, i - dist), min(i + dist + 1, lb)
        for j in range(lo, hi):
            if not mb[j] and a[i] == b[j]:
                ma[i] = mb[j] = True
                matches += 1
                break
    if not matches:
        return 0.0
    t, k = 0, 0
    for i in range(la):
        if ma[i]:
            while not mb[k]:
                k += 1
            if a[i] != b[k]:
                t += 1
            k += 1
    t /= 2
    jaro = (matches / la + matches / lb + (matches - t) / matches) / 3.0
    prefix = 0
    for x, y in zip(a[:4], b[:4]):
        if x != y:
            break
        prefix += 1
    return jaro + prefix * p * (1.0 - jaro)


def similarity(query_norm: str, cand_norm: str) -> tuple[float, str]:
    """Best of (a) Jaro-Winkler on token-sorted strings and (b) length-weighted token alignment."""
    if not query_norm or not cand_norm:
        return 0.0, "empty"
    qt, ct = query_norm.split(), cand_norm.split()
    sorted_score = jaro_winkler(" ".join(sorted(qt)), " ".join(sorted(ct)))
    total_len = sum(len(t) for t in qt)
    matched = 0.0
    used = set()
    for t in qt:
        best, best_j = 0.0, None
        for j, c in enumerate(ct):
            if j in used:
                continue
            s = jaro_winkler(t, c)
            if s > best:
                best, best_j = s, j
        if best_j is not None and best >= 0.85:
            used.add(best_j)
        matched += best * len(t)
    token_score = matched / total_len if total_len else 0.0
    coverage = len(used) / len(ct)
    token_score *= 0.85 + 0.15 * coverage  # small penalty when candidate has extra unmatched tokens
    if token_score >= sorted_score:
        return round(token_score, 4), f"token alignment ({len(used)}/{len(ct)} candidate tokens matched)"
    return round(sorted_score, 4), "Jaro-Winkler on token-sorted name"


class WatchlistIndex:
    """In-memory blocking index over normalised watchlist names (primary + aliases)."""

    def __init__(self, version: str):
        self.version = version
        self.entries: list[dict] = []
        self.blocks: dict = defaultdict(set)

    def add(self, entry_id: int, names: list[str], meta: dict) -> None:
        idx = len(self.entries)
        self.entries.append({"id": entry_id, "names": names, "meta": meta})
        for n in names:
            for tok in n.split():
                if len(tok) >= 2:
                    self.blocks[tok[:3]].add(idx)

    def candidates(self, query_norm: str) -> set:
        out = set()
        for tok in query_norm.split():
            if len(tok) >= 2:
                out |= self.blocks.get(tok[:3], set())
        return out

    def screen(self, query: str, threshold: float = 0.88, limit: int = 10) -> list[dict]:
        qn = normalize(query)
        results = []
        for idx in self.candidates(qn):
            e = self.entries[idx]
            best, how, which = 0.0, "", ""
            for n in e["names"]:
                s, method = similarity(qn, n)
                if s > best:
                    best, how, which = s, method, n
            if best >= threshold:
                results.append({"entry_id": e["id"], "score": best, "matched_name": which, "method": how, **e["meta"]})
        results.sort(key=lambda r: -r["score"])
        return results[:limit]
