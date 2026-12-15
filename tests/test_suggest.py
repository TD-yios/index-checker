from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import suggest as S


class ParserTests(unittest.TestCase):
    def test_baidu(self):
        text = json.dumps({"q": "储能", "g": [{"q": "储能电池"}, {"q": "储能柜"}]})
        self.assertEqual(S._parse_baidu(text), ["储能电池", "储能柜"])

    def test_bing(self):
        text = json.dumps(["储能", ["储能电池", "储能柜"]])
        self.assertEqual(S._parse_bing(text), ["储能电池", "储能柜"])

    def test_360(self):
        text = json.dumps({"result": [{"word": "储能电站"}, {"word": "储能系统"}]})
        self.assertEqual(S._parse_360(text), ["储能电站", "储能系统"])

    def test_sogou_window_wrapper(self):
        text = 'window.sogou.sug(["储能",["储能柜","储能概念"]], "0");'
        self.assertEqual(S._parse_sogou(text), ["储能柜", "储能概念"])

    def test_sogou_broken(self):
        with self.assertRaises(S.SuggestError):
            S._parse_sogou("not a sug payload")

    def test_taobao(self):
        text = json.dumps({"result": [["储能电池", "1"], ["储能柜", "2"]]})
        self.assertEqual(S._parse_taobao(text), ["储能电池", "储能柜"])

    def test_google_is_bing_shape(self):
        text = json.dumps(["storage", ["storage battery", "storage system"]])
        self.assertEqual(S._parse_google(text), ["storage battery", "storage system"])

    def test_bad_json(self):
        with self.assertRaises(S.SuggestError):
            S._parse_baidu("<html>")


class CleanWordTests(unittest.TestCase):
    def test_strips_and_flattens(self):
        self.assertEqual(S.clean_word("  储能\n电池\t "), "储能 电池")

    def test_drops_punctuation_edges(self):
        self.assertEqual(S.clean_word("储能，"), "储能")

    def test_drops_too_long(self):
        self.assertEqual(S.clean_word("储" * 61), "")

    def test_empty(self):
        self.assertEqual(S.clean_word(None), "")


class FetchTests(unittest.TestCase):
    def test_unknown_engine(self):
        with self.assertRaises(S.SuggestError):
            S.fetch_words("yahoo", "储能")

    def test_google_needs_proxy(self):
        with self.assertRaises(S.SuggestError):
            S.fetch_words("google", "储能")

    def test_fetch_cleans_and_dedupes(self):
        payload = json.dumps({"g": [{"q": "储能电池"}, {"q": " 储能电池 "}, {"q": ""}]})
        with mock.patch.object(S, "_get_text", return_value=payload) as get:
            words = S.fetch_words("baidu", "储能")
        self.assertEqual(words, ["储能电池"])
        get.assert_called_once()
        self.assertIn("wd=%E5%82%A8%E8%83%BD", get.call_args[0][0])

    def test_google_passes_proxy(self):
        payload = json.dumps(["储能", ["储能柜"]])
        with mock.patch.object(S, "_get_text", return_value=payload) as get:
            words = S.fetch_words("google", "储能", proxy="http://127.0.0.1:7897")
        self.assertEqual(words, ["储能柜"])
        self.assertEqual(get.call_args.kwargs["proxy"], "http://127.0.0.1:7897")


class GoogleReadyTests(unittest.TestCase):
    def test_empty_proxy(self):
        ok, msg = S.google_ready("")
        self.assertFalse(ok)
        self.assertIn("代理", msg)

    def test_domestic_egress(self):
        info = {"ip": "221.217.172.173", "country": "CN", "city": "Beijing"}
        with mock.patch.object(S, "egress_info", return_value=info):
            ok, msg = S.google_ready("http://127.0.0.1:7897")
        self.assertFalse(ok)
        self.assertIn("国内", msg)

    def test_overseas_egress(self):
        info = {"ip": "157.254.23.2", "country": "Hong Kong", "city": "Hong Kong"}
        with mock.patch.object(S, "egress_info", return_value=info):
            ok, _msg = S.google_ready("http://127.0.0.1:7897")
        self.assertTrue(ok)

    def test_egress_unreachable(self):
        with mock.patch.object(S, "egress_info", side_effect=S.SuggestError("出口检测失败")):
            ok, msg = S.google_ready("http://127.0.0.1:7897")
        self.assertFalse(ok)
        self.assertIn("出口检测失败", msg)


class HarvestTests(unittest.TestCase):
    def _fake(self, table, calls):
        def fake(engine, keyword, *, proxy="", timeout=S.TIMEOUT):
            calls.append((engine, keyword))
            return list(table.get((engine, keyword), []))
        return fake

    def test_merge_dedupe_and_sort(self):
        table = {
            ("baidu", "储能"): ["储能电池", "储能柜"],
            ("bing", "储能"): ["储能电池", "储能电站"],
            ("baidu", "储能电池"): ["储能电池"],
            ("bing", "储能电池"): [],
        }
        events, calls = [], []
        with mock.patch.object(S, "fetch_words", self._fake(table, calls)):
            result = S.harvest(
                S.HarvestOptions(seeds=["储能"], engines=["baidu", "bing"], depth=1,
                                 cap_per_layer=5, delay=0),
                on_event=events.append,
            )
        self.assertEqual(len(result), 3)
        top = result[0]
        self.assertEqual(top.word, "储能电池")
        self.assertEqual(top.engines, {"baidu", "bing"})
        self.assertEqual(top.sources, "百度 + Bing")
        self.assertEqual(len(calls), 2)
        self.assertEqual(events[-1], {"type": "done", "words": 3, "requests": 2, "errors": 0})

    def test_second_layer_expands_new_words(self):
        table = {
            ("baidu", "储能"): ["储能电池"],
            ("baidu", "储能电池"): ["储能电池价格"],
        }
        calls = []
        with mock.patch.object(S, "fetch_words", self._fake(table, calls)):
            result = S.harvest(
                S.HarvestOptions(seeds=["储能"], engines=["baidu"], depth=2,
                                 cap_per_layer=1, delay=0),
            )
        self.assertEqual([i.word for i in result], ["储能电池", "储能电池价格"])
        self.assertEqual(result[1].layer, 2)
        self.assertEqual([c[1] for c in calls], ["储能", "储能电池"])

    def test_error_does_not_kill_run(self):
        events, calls = [], []

        def fake(engine, keyword, *, proxy="", timeout=S.TIMEOUT):
            calls.append(keyword)
            if engine == "bing":
                raise S.SuggestError("HTTP 429")
            return ["储能柜"]

        with mock.patch.object(S, "fetch_words", fake):
            result = S.harvest(
                S.HarvestOptions(seeds=["储能"], engines=["baidu", "bing"], depth=1, delay=0),
                on_event=events.append,
            )
        self.assertEqual([i.word for i in result], ["储能柜"])
        self.assertEqual(events[-1]["errors"], 1)
        self.assertTrue(any(e["type"] == "error" and e["engine"] == "bing" for e in events))

    def test_max_words_cap(self):
        table = {("baidu", "储能"): ["储能1", "储能2", "储能3"]}
        with mock.patch.object(S, "fetch_words", self._fake(table, [])):
            result = S.harvest(
                S.HarvestOptions(seeds=["储能"], engines=["baidu"], depth=1,
                                 delay=0, max_words=2),
            )
        self.assertEqual(len(result), 2)

    def test_stop_before_start(self):
        calls = []
        with mock.patch.object(S, "fetch_words", self._fake({}, calls)):
            result = S.harvest(S.HarvestOptions(seeds=["储能"], depth=2),
                               should_stop=lambda: True)
        self.assertEqual(result, [])
        self.assertEqual(calls, [])

    def test_empty_seeds(self):
        self.assertEqual(S.harvest(S.HarvestOptions(seeds=["  ", ""])), [])

    def test_word_event_carries_layer_and_sources_on_hit(self):
        table = {("baidu", "储能"): ["储能柜"], ("bing", "储能"): ["储能柜"]}
        events, calls = [], []
        with mock.patch.object(S, "fetch_words", self._fake(table, calls)):
            S.harvest(S.HarvestOptions(seeds=["储能"], engines=["baidu", "bing"], depth=1, delay=0),
                      on_event=events.append)
        word = [e for e in events if e["type"] == "word"][0]
        self.assertEqual((word["word"], word["layer"]), ("储能柜", 1))
        hit = [e for e in events if e["type"] == "hit"][-1]
        self.assertEqual(hit["sources"], "百度 + Bing")
        self.assertEqual(hit["count"], 2)


class ExportTests(unittest.TestCase):
    def test_csv_bom_and_quote(self):
        items = [S.SuggestItem("储能", {"baidu", "google"}, 1),
                 S.SuggestItem('储"能柜', {"so360"}, 2)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            back = S.export_csv(path, items)
            raw = Path(back).read_bytes()
            text = raw.decode("utf-8")
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn("关键词,来源引擎,引擎数,层级", text)
        self.assertIn('"储能","百度 + Google",2,1', text)
        self.assertIn('"储""能柜","360",1,2', text)


class SettingsTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "suggest.json"
            with mock.patch.object(S, "settings_path", return_value=target):
                S.save_settings({"google_proxy": "http://127.0.0.1:7897"})
                loaded = S.load_settings()
            self.assertEqual(loaded["google_proxy"], "http://127.0.0.1:7897")

    def test_broken_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "suggest.json"
            target.write_text("{not json", encoding="utf-8")
            with mock.patch.object(S, "settings_path", return_value=target):
                self.assertEqual(S.load_settings(), {})

    def test_save_swallows_oserror(self):
        with mock.patch.object(S, "settings_path", return_value=Path("Z:/no/such/dir/x.json")):
            S.save_settings({"a": 1})


if __name__ == "__main__":
    unittest.main()