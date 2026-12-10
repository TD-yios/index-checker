"""从 SF 安装包抽 issue 文案（中/英）。可复现，勿手改产物。"""
from __future__ import annotations
import json, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JAR = Path(r"C:\Program Files (x86)\Screaming Frog SEO Spider\ScreamingFrogSEOSpider.jar")


def extract(name: str) -> dict[str, dict[str, str]]:
    raw = zipfile.ZipFile(JAR).read(f"translations/{name}").decode("utf-8", "replace")
    kv: dict[str, str] = {}
    for line in raw.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            kv.setdefault(k.strip(), v.strip())
    out: dict[str, dict[str, str]] = {}
    for k, v in kv.items():
        if not k.startswith("issue."):
            continue
        for kind in ("description", "tip"):
            if k.endswith("." + kind):
                out.setdefault(k[6:-len(kind) - 1], {})[kind] = v
    return out


for lang, fname in (("en", "SeoSpider_en.properties"), ("zh", "SeoSpider_zh.properties")):
    data = extract(fname)
    path = ROOT / "tools" / f"sf_issue_text{'' if lang == 'en' else '_zh'}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(lang, len(data), "->", path.name)
