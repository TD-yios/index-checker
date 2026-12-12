from __future__ import annotations

import json
import unittest

from core.submit.account_import import parse_accounts_text


class AccountImportTests(unittest.TestCase):
    def test_csv_with_header(self):
        text = (
            "site,cookie,label,proxy_url,expected_ip\n"
            "https://www.example.com,\"Cookie: BDUSS=abc; STOKEN=def\",A,"
            "http://127.0.0.1:9001,203.0.113.11\n"
        )
        drafts, errors = parse_accounts_text(text, "ck.csv")
        self.assertEqual(errors, [])
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["engine"], "baidu_ck")
        self.assertEqual(drafts[0]["site"], "https://www.example.com")
        self.assertEqual(drafts[0]["credential"], "BDUSS=abc; STOKEN=def")
        self.assertEqual(drafts[0]["label"], "A")
        self.assertEqual(drafts[0]["proxy_url"], "http://127.0.0.1:9001")
        self.assertEqual(drafts[0]["expected_ip"], "203.0.113.11")

    def test_csv_with_chinese_header(self):
        text = "站点,凭证,备注\nwww.example.org,BDUSS=x,官网\n"
        drafts, errors = parse_accounts_text(text, "ck.csv")
        self.assertEqual(errors, [])
        self.assertEqual(drafts[0]["site"], "https://www.example.org")
        self.assertEqual(drafts[0]["credential"], "BDUSS=x")

    def test_json_wrapper_and_proxy(self):
        text = json.dumps({"accounts": [{
            "site": "www.example.com", "cookie": "BDUSS=abc",
            "label": "A", "proxy_url": "socks5://127.0.0.1:1080",
            "expected_ip": "203.0.113.11",
        }]})
        drafts, errors = parse_accounts_text(text, "ck.json")
        self.assertEqual(errors, [])
        self.assertEqual(drafts[0]["proxy_url"], "socks5://127.0.0.1:1080")

    def test_text_pipe(self):
        text = "www.example.com | BDUSS=abc; STOKEN=def | A\nwww.example.org|BDUSS=xyz|B\n"
        drafts, errors = parse_accounts_text(text, "ck.txt")
        self.assertEqual(errors, [])
        self.assertEqual([d["site"] for d in drafts],
                         ["https://www.example.com", "https://www.example.org"])

    def test_missing_bduss_is_rejected(self):
        drafts, errors = parse_accounts_text("www.example.com|STOKEN=x", "ck.txt")
        self.assertEqual(drafts, [])
        self.assertIn("缺少 BDUSS", errors[0])

    def test_expected_ip_without_proxy_is_rejected(self):
        text = json.dumps([{
            "site": "www.example.com", "cookie": "BDUSS=abc",
            "expected_ip": "203.0.113.11",
        }])
        drafts, errors = parse_accounts_text(text, "ck.json")
        self.assertEqual(drafts, [])
        self.assertIn("没有代理", errors[0])

    def test_duplicate_site_and_cookie_is_rejected(self):
        text = "www.example.com|BDUSS=abc\nwww.example.com|BDUSS=abc\n"
        drafts, errors = parse_accounts_text(text, "ck.txt")
        self.assertEqual(len(drafts), 1)
        self.assertIn("重复", errors[0])


if __name__ == "__main__":
    unittest.main()
