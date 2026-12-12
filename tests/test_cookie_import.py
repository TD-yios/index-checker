from __future__ import annotations

import json
import unittest

from core.submit.cookies import cookie_stats, parse_cookie_text


class CookieImportTests(unittest.TestCase):
    def test_raw_header(self):
        self.assertEqual(
            parse_cookie_text("Cookie: BDUSS=abc; STOKEN=def"),
            "BDUSS=abc; STOKEN=def",
        )

    def test_curl_header(self):
        text = "curl 'https://ziyuan.baidu.com/linksubmit/url' -H 'Cookie: BDUSS=abc; STOKEN=def'"
        self.assertEqual(parse_cookie_text(text), "BDUSS=abc; STOKEN=def")

    def test_editthiscookie_json_filters_other_domains(self):
        text = json.dumps([
            {"domain": ".baidu.com", "name": "BDUSS", "value": "abc"},
            {"domain": ".baidu.com", "name": "STOKEN", "value": "def"},
            {"domain": ".example.com", "name": "foo", "value": "bar"},
        ])
        self.assertEqual(parse_cookie_text(text), "BDUSS=abc; STOKEN=def")

    def test_netscape_cookie_file(self):
        text = (
            ".baidu.com\tTRUE\t/\tFALSE\t0\tBDUSS\tabc\n"
            ".baidu.com\tTRUE\t/\tFALSE\t0\tSTOKEN\tdef\n"
            ".example.com\tTRUE\t/\tFALSE\t0\tfoo\tbar\n"
        )
        self.assertEqual(parse_cookie_text(text), "BDUSS=abc; STOKEN=def")

    def test_value_can_contain_equals(self):
        self.assertEqual(parse_cookie_text("BDUSS=a=b=c; STOKEN=x"), "BDUSS=a=b=c; STOKEN=x")

    def test_stats_requires_bduss(self):
        stats = cookie_stats("STOKEN=def")
        self.assertFalse(stats["has_bduss"])
        self.assertEqual(stats["count"], 1)


if __name__ == "__main__":
    unittest.main()
