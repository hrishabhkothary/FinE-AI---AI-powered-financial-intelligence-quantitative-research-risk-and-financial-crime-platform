"""Approved-knowledge retrieval for the AI Copilot (pure-Python BM25 over local Markdown documents)."""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("the a an and or of to in for on with is are be by as at from that this it its into than then can not no".split())
_LOCK = threading.Lock()
_INDEX: dict = {}


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def _chunks(path: Path, root: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    parts = re.split(r"\n(?=#{1,3} )", text)
    title = path.stem.replace("_", " ")
    for p in parts:
        p = p.strip()
        if len(p) < 40:
            continue
        head = p.splitlines()[0].lstrip("# ").strip()
        for i in range(0, len(p), 1800):  # keep chunks small for the context window
            yield {"doc": str(path.relative_to(root)).replace("\\", "/"), "title": title, "section": head, "text": p[i:i + 1800]}


def build(docs_dir: str) -> dict:
    root = Path(docs_dir)
    chunks = []
    for sub in ("knowledge", "manual"):
        d = root / sub
        if d.exists():
            for f in sorted(d.glob("*.md")):
                chunks.extend(_chunks(f, root))
    toks = [_tokens(c["section"] + " " + c["text"]) for c in chunks]
    df = Counter()
    for t in toks:
        df.update(set(t))
    avg = sum(len(t) for t in toks) / max(len(toks), 1)
    return {"chunks": chunks, "toks": [Counter(t) for t in toks], "lens": [len(t) for t in toks], "df": df,
            "n": len(chunks), "avg": avg}


def search(docs_dir: str, query: str, k: int = 4) -> list[dict]:
    with _LOCK:
        idx = _INDEX.get(docs_dir)
        if idx is None:
            idx = _INDEX[docs_dir] = build(docs_dir)
    q = _tokens(query)
    if not q or not idx["n"]:
        return []
    k1, b = 1.5, 0.75
    scores = []
    for i, tf in enumerate(idx["toks"]):
        s = 0.0
        for t in q:
            f = tf.get(t)
            if not f:
                continue
            idf = math.log(1 + (idx["n"] - idx["df"][t] + 0.5) / (idx["df"][t] + 0.5))
            s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * idx["lens"][i] / idx["avg"]))
        if s > 0:
            scores.append((s, i))
    scores.sort(reverse=True)
    return [{**idx["chunks"][i], "score": round(s, 3)} for s, i in scores[:k]]


def reset() -> None:
    with _LOCK:
        _INDEX.clear()
