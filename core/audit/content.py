"""内容指纹：datasketch 的 MinHash + LSH，用来找近似重复页面（对标 Near Duplicate）。

对标 Screaming Frog 的 minhash / hanlp 组合：中文用 jieba 分词（等价 hanlp 分词），
指纹用 datasketch 的 MinHash（128 个置换）+ MinHashLSH，不再自己实现哈希与分桶。
"""

from __future__ import annotations

import re
from typing import Iterable

import jieba
import numpy as np
from datasketch import MinHash, MinHashLSH

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_WORD = re.compile(r"[a-z0-9]+")
_PUNCT = re.compile(r"^[\W_]+$", re.UNICODE)
_SPACE = re.compile(r"\s+")

NUM_PERM = 128


def tokens(text: str, limit: int = 4000) -> list[str]:
    """中文用 jieba 词粒度，英文按词；标点与空白丢掉。"""
    text = _SPACE.sub(" ", text or "")[: limit * 2]
    grams = [w.strip().lower() for w in jieba.lcut(text) if w.strip()]
    grams = [w for w in grams if not _PUNCT.match(w)]
    grams += _WORD.findall(text.lower())
    return grams or _WORD.findall(text.lower())


def minhash(text: str) -> MinHash:
    m = MinHash(num_perm=NUM_PERM)
    for gram in set(tokens(text)):
        m.update(gram.encode("utf-8", "ignore"))
    return m


def fingerprint(text: str) -> bytes:
    """返回 64 个最小哈希值（uint64 数组的字节串），空内容返回 b""。"""
    if not tokens(text):
        return b""
    return minhash(text).digest().tobytes()


def from_fingerprint(blob: bytes) -> MinHash:
    values = np.frombuffer(blob, dtype=np.uint32)
    return MinHash(num_perm=NUM_PERM, hashvalues=values, scheme="affine32")


def jaccard(a: bytes, b: bytes) -> float:
    return float(from_fingerprint(a).jaccard(from_fingerprint(b)))


def find_near_duplicates(rows: Iterable[dict], threshold: float = 0.85,
                         min_words: int = 80) -> dict[str, tuple[str, float]]:
    """rows: [{key,url,minhash,words}]；返回 {key: (对方url, 相似度)}，每组只报一次。"""
    usable = []
    for row in rows:
        blob = row.get("minhash")
        if not blob or int(row.get("words") or 0) < min_words:
            continue
        usable.append(row)

    lsh = MinHashLSH(threshold=threshold, num_perm=NUM_PERM)
    for row in usable:
        lsh.insert(row["key"], from_fingerprint(row["minhash"]))

    out: dict[str, tuple[str, float]] = {}
    seen_pairs: set[tuple[str, str]] = set()
    by_key = {row["key"]: row for row in usable}
    for row in usable:
        for other_key in lsh.query(from_fingerprint(row["minhash"])):
            if other_key == row["key"]:
                continue
            pair = tuple(sorted((row["key"], other_key)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            other = by_key[other_key]
            score = jaccard(row["minhash"], other["minhash"])
            if score < threshold:
                continue
            out.setdefault(row["key"], (other["url"], score))
            out.setdefault(other_key, (row["url"], score))
    return out
