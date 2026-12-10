"""可读性、拼写与语种：直接用现成库（对应 SF 的 language-detector / languagetool / hunspell）。

- 语种识别：langdetect（Screaming Frog 用 language-detector-0.6）
- 可读性：textstat（Flesch Reading Ease、Flesch-Kincaid Grade）
- 拼写：pyspellchecker（Screaming Frog 用 sf-hunspell / morfologik）

重库按需加载，避免拖慢应用启动。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]{2,}")

_textstat = None
_detect = None
_speller = None


def _nltk_data() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "assets" / "nltk_data"
    return Path(__file__).resolve().parents[2] / "assets" / "nltk_data"


def _load_textstat():
    global _textstat
    if _textstat is not None:
        return _textstat
    import nltk

    data = _nltk_data()
    if data.exists() and str(data) not in nltk.data.path:
        nltk.data.path.insert(0, str(data))
    import textstat

    _textstat = textstat
    return _textstat


def _detector():
    global _detect
    if _detect is None:
        from langdetect import DetectorFactory, detect

        DetectorFactory.seed = 0
        _detect = detect
    return _detect


def _spell() -> "SpellChecker":  # noqa: F821
    global _speller
    if _speller is None:
        from spellchecker import SpellChecker

        _speller = SpellChecker(language="en")
    return _speller


def analyze(text: str) -> dict[str, object]:
    """返回 {lang, readability, grade, misspellings, misspell_words}；不做时为空值。"""
    out: dict[str, object] = {"lang": "", "readability": 0.0, "grade": 0.0,
                              "misspellings": 0, "misspell_words": ""}
    body = (text or "").strip()
    if len(body) < 80:
        return out
    try:
        lang = _detector()(body[:1200])
    except Exception:
        lang = ""
    out["lang"] = lang
    if not lang.startswith("en"):
        return out

    words = _WORD.findall(body)
    if len(words) < 30:
        return out
    stat = _load_textstat()
    out["readability"] = round(float(stat.flesch_reading_ease(body)), 1)
    out["grade"] = round(float(stat.flesch_kincaid_grade(body)), 1)
    unknown = sorted(_spell().unknown({w.lower() for w in words}))
    out["misspellings"] = len(unknown)
    out["misspell_words"] = "、".join(unknown[:8])[:200]
    return out
