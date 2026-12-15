"""关键词挖掘：六大搜索引擎的联想词（下拉词）递归收割。

- 全部走引擎官方联想接口，不需要任何 key
- Google 在境内直连不通，必须单独指定海外出口（http / socks5 代理）
- 只做“用户会搜什么”的挖掘，不提供搜索量
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import requests

from .library import library_data_dir

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
TIMEOUT = 8
RETRY = 2
MAX_WORDS = 5000

ENGINE_LABELS = {
    "baidu": "百度",
    "bing": "Bing",
    "so360": "360",
    "sogou": "搜狗",
    "taobao": "淘宝",
    "google": "Google",
}
ENGINE_ORDER = ["baidu", "bing", "so360", "sogou", "taobao", "google"]
NEEDS_PROXY = {"google"}

REFERERS = {
    "baidu": "https://www.baidu.com/",
    "bing": "https://www.bing.com/",
    "so360": "https://www.so.com/",
    "sogou": "https://www.sogou.com/",
    "taobao": "https://www.taobao.com/",
    "google": "https://www.google.com/",
}


class SuggestError(RuntimeError):
    """抓取或解析失败，消息直接展示给用户。"""


# ---------------- 请求 ----------------
def _session(proxy: str = "") -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept": "*/*"})
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    return session


def _get_text(url: str, *, engine: str, proxy: str = "", timeout: int = TIMEOUT) -> str:
    session = _session(proxy)
    last = ""
    for attempt in range(RETRY + 1):
        try:
            resp = session.get(url, timeout=timeout,
                               headers={"Referer": REFERERS.get(engine, "")})
            if resp.status_code != 200:
                last = f"HTTP {resp.status_code}"
            else:
                resp.encoding = resp.encoding or "utf-8"
                return resp.text
        except Exception as exc:  # 连接 / 代理 / 超时
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(0.4 * (attempt + 1))
    raise SuggestError(last or "请求失败")


# ---------------- 解析 ----------------
def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise SuggestError("返回不是合法 JSON") from exc


def _parse_baidu(text: str) -> list[str]:
    data = _json(text)
    return [str(item.get("q") or "") for item in data.get("g") or [] if isinstance(item, dict)]


def _parse_bing(text: str) -> list[str]:
    data = _json(text)
    return [str(x) for x in (data[1] if isinstance(data, list) and len(data) > 1 else [])]


def _parse_360(text: str) -> list[str]:
    data = _json(text)
    return [str(item.get("word") or "") for item in data.get("result") or [] if isinstance(item, dict)]


def _parse_sogou(text: str) -> list[str]:
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise SuggestError("搜狗返回结构异常")
    data = _json(text[start:end + 1])
    return [str(x) for x in (data[1] if len(data) > 1 else [])]


def _parse_taobao(text: str) -> list[str]:
    data = _json(text)
    return [str(row[0]) for row in data.get("result") or [] if isinstance(row, list) and row]


def _parse_google(text: str) -> list[str]:
    return _parse_bing(text)


URLS = {
    "baidu": lambda kw: "https://www.baidu.com/sugrec?prod=pc&wd=" + urllib.parse.quote(kw),
    "bing": lambda kw: "https://api.bing.com/osjson.aspx?query=" + urllib.parse.quote(kw),
    "so360": lambda kw: ("https://sug.so.360.cn/suggest?word=" + urllib.parse.quote(kw)
                         + "&encodein=utf-8&encodeout=utf-8"),
    "sogou": lambda kw: "https://sor.html5.qq.com/api/getsug?key=" + urllib.parse.quote(kw),
    "taobao": lambda kw: "https://suggest.taobao.com/sug?code=utf-8&q=" + urllib.parse.quote(kw),
    "google": lambda kw: ("https://suggestqueries.google.com/complete/search?"
                          "client=firefox&hl=zh-CN&q=" + urllib.parse.quote(kw)),
}
PARSERS = {
    "baidu": _parse_baidu,
    "bing": _parse_bing,
    "so360": _parse_360,
    "sogou": _parse_sogou,
    "taobao": _parse_taobao,
    "google": _parse_google,
}

_CLEAN = re.compile(r"[\r\n\t]+")


def clean_word(raw: Any) -> str:
    text = _CLEAN.sub(" ", str(raw or "")).strip()
    text = text.strip(" ,，。;；")
    if len(text) > 60:
        return ""
    return text


def fetch_words(engine: str, keyword: str, *, proxy: str = "", timeout: int = TIMEOUT) -> list[str]:
    if engine not in URLS:
        raise SuggestError(f"未知引擎：{engine}")
    if engine in NEEDS_PROXY and not proxy:
        raise SuggestError("Google 需要海外出口，先配置代理")
    text = _get_text(URLS[engine](keyword), engine=engine, proxy=proxy, timeout=timeout)
    words: list[str] = []
    for word in PARSERS[engine](text):
        word = clean_word(word)
        if word and word not in words:
            words.append(word)
    return words


# ---------------- 出口自检 ----------------
def egress_info(proxy: str = "", timeout: int = TIMEOUT) -> dict[str, str]:
    """返回 {"ip","country","city"}；两个探测源都失败就抛错。"""
    for url in ("https://ipinfo.io/json", "https://api.ip.sb/geoip"):
        try:
            data = _json(_get_text(url, engine="google", proxy=proxy, timeout=timeout))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("ip"):
            return {
                "ip": str(data.get("ip") or ""),
                "country": str(data.get("country") or data.get("country_code") or ""),
                "city": str(data.get("city") or ""),
            }
    raise SuggestError("出口检测失败：ipinfo.io 与 ip.sb 都不可用")


def google_ready(proxy: str) -> tuple[bool, str]:
    if not proxy.strip():
        return False, "未配置代理：Google 在境内直连会超时"
    try:
        info = egress_info(proxy)
    except SuggestError as exc:
        return False, str(exc)
    country = info["country"].upper()
    if country == "CN":
        return False, f"出口仍是国内（{info['ip']} · {info['city'] or 'CN'}），Google 会超时"
    return True, f"出口 {info['ip']} · {country} {info['city']}".strip()


# ---------------- 收割 ----------------
@dataclass
class SuggestItem:
    word: str
    engines: set[str] = field(default_factory=set)
    layer: int = 1

    @property
    def sources(self) -> str:
        return " + ".join(ENGINE_LABELS[e] for e in ENGINE_ORDER if e in self.engines)


@dataclass
class HarvestOptions:
    seeds: list[str]
    engines: list[str] = field(default_factory=lambda: list(ENGINE_ORDER[:5]))
    depth: int = 2
    cap_per_layer: int = 60
    delay: float = 0.15
    timeout: int = TIMEOUT
    google_proxy: str = ""
    max_words: int = MAX_WORDS


def harvest(
    options: HarvestOptions,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[SuggestItem]:
    emit = on_event or (lambda _e: None)
    stop = should_stop or (lambda: False)
    items: dict[str, SuggestItem] = {}
    used_as_seed: set[str] = set()
    frontier = [w for w in dict.fromkeys(clean_word(s) for s in options.seeds) if w]
    requests_made = 0
    errors = 0

    for layer in range(1, max(1, options.depth) + 1):
        if not frontier or stop():
            break
        batch = frontier[: max(1, options.cap_per_layer)]
        emit({"type": "layer", "layer": layer, "batch": len(batch), "words": len(items)})
        next_frontier: list[str] = []
        for index, word in enumerate(batch):
            if stop():
                break
            used_as_seed.add(word)
            for engine in options.engines:
                if stop():
                    break
                proxy = options.google_proxy if engine in NEEDS_PROXY else ""
                try:
                    words = fetch_words(engine, word, proxy=proxy, timeout=options.timeout)
                    requests_made += 1
                except Exception as exc:
                    errors += 1
                    emit({"type": "error", "engine": engine, "word": word, "message": str(exc)})
                    continue
                for raw in words:
                    candidate = clean_word(raw)
                    if not candidate:
                        continue
                    item = items.get(candidate)
                    if item is None:
                        if len(items) >= options.max_words:
                            continue
                        item = SuggestItem(candidate, set(), layer)
                        items[candidate] = item
                        emit({"type": "word", "word": candidate, "sources": item.sources, "layer": layer,
                              "count": len(item.engines)})
                    item.engines.add(engine)
                    emit({"type": "hit", "word": candidate,
                          "sources": item.sources, "count": len(item.engines)})
                    if candidate not in used_as_seed:
                        next_frontier.append(candidate)
                if options.delay:
                    time.sleep(options.delay)
            emit({"type": "progress", "layer": layer, "done": index + 1,
                  "total": len(batch), "words": len(items), "requests": requests_made,
                  "errors": errors})
        frontier = list(dict.fromkeys(next_frontier))
        emit({"type": "layer_done", "layer": layer, "words": len(items),

              "requests": requests_made, "errors": errors})

    result = list(items.values())
    result.sort(key=lambda i: (-len(i.engines), i.layer, i.word))
    emit({"type": "done", "words": len(result), "requests": requests_made, "errors": errors})
    return result


# ---------------- 导出 / 配置 ----------------
def export_csv(path: str | Path, items: Iterable[SuggestItem]) -> str:
    target = Path(path)
    lines = ["关键词,来源引擎,引擎数,层级"]
    for item in items:
        word = item.word.replace('"', '""')
        sources = item.sources.replace('"', '""')
        lines.append(f'"{word}","{sources}",{len(item.engines)},{item.layer}')
    with open(target, "w", encoding="utf-8", newline="") as handle:
        handle.write("\ufeff" + "\n".join(lines) + "\n")
    return str(target)


def settings_path() -> Path:
    return library_data_dir() / "suggest.json"


def load_settings() -> dict[str, Any]:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass