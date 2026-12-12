from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.submit.baidu import (
    BaiduCKSubmitter, BaiduTokenSubmitter, _as_list, normalize_cookie,
)
from core.submit.base import SubmitResult
from core.submit.bing import BingSubmitter
from core.submit.http import EgressMismatch, proxy_url_for, verify_egress
from core.submit.indexnow import IndexNowSubmitter
from core.submit.store import SubmitStore
from core.submit.urls import dedupe_urls, normalize_url, same_site
from core.submit.worker import submit_accounts


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "", data=None):
        self.status_code = status_code
        self.text = text
        self._data = data
        self.headers = {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeSession:
    def __init__(self, responses: list[FakeResponse] | None = None):
        self.responses = list(responses or [])
        self.calls: list[tuple[str, str, dict]] = []

    def post(self, url: str, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)

    def get(self, url: str, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.responses.pop(0)


class UrlTests(unittest.TestCase):
    def test_normalize_strips_fragment_and_tracking(self):
        self.assertEqual(
            normalize_url("Example.com/a?utm_source=x&id=3#top"),
            "https://example.com/a?id=3",
        )

    def test_dedupe_skips_invalid_and_duplicates(self):
        good, skipped = dedupe_urls([
            "https://a.com/x", "https://a.com/x#y", "bad", "ftp://a.com/x",
        ])
        self.assertEqual(good, ["https://a.com/x"])
        self.assertEqual(len(skipped), 2)

    def test_same_site_subdomain(self):
        self.assertTrue(same_site("https://www.example.com/a", "example.com"))
        self.assertFalse(same_site("https://other.com/a", "example.com"))

    def test_invalid_list_can_be_newline_text(self):
        self.assertEqual(_as_list("https://a.com/x\nhttps://a.com/y"),
                         ["https://a.com/x", "https://a.com/y"])

    def test_cookie_normalized(self):
        value = normalize_cookie("Cookie: BDUSS=abc;\n STOKEN=def\r\n")
        self.assertEqual(value, "BDUSS=abc; STOKEN=def")


class BaiduTokenTests(unittest.TestCase):
    def test_success_mapping_and_remain(self):
        session = FakeSession([FakeResponse(data={"success": 1, "remain": 98})])
        sub = BaiduTokenSubmitter({
            "site": "https://example.com", "credential": "tok",
        }, session=session)
        results = sub.submit(["https://example.com/a", "https://example.com/b"])
        self.assertTrue(results[0].ok)
        self.assertFalse(results[1].ok)
        self.assertEqual(results[0].remain, 98)
        self.assertEqual(len(session.calls[0][2]["data"].decode().splitlines()), 2)

    def test_invalid_first_url_is_not_marked_success(self):
        bad = "https://example.com/bad"
        good = "https://example.com/good"
        session = FakeSession([FakeResponse(data={
            "success": 1, "not_valid": [bad], "remain": 5,
        })])
        sub = BaiduTokenSubmitter({
            "site": "https://example.com", "credential": "tok",
        }, session=session)
        results = sub.submit([bad, good])
        self.assertFalse(results[0].ok)
        self.assertTrue(results[1].ok)
        self.assertIn("not_valid", results[0].message)

    def test_not_same_site(self):
        url = "https://other.com/a"
        session = FakeSession([FakeResponse(data={
            "success": 0, "not_same_site": [url], "remain": 10,
        })])
        sub = BaiduTokenSubmitter({
            "site": "https://example.com", "credential": "tok",
        }, session=session)
        result = sub.submit([url])[0]
        self.assertFalse(result.ok)
        self.assertIn("not_same_site", result.message)


class BaiduCKTests(unittest.TestCase):
    def test_cookie_login_expired(self):
        session = FakeSession([FakeResponse(text="<html>请登录百度账号</html>")])
        sub = BaiduCKSubmitter({
            "site": "https://example.com", "credential": "BDUSS=abc",
        }, session=session)
        result = sub.submit(["https://example.com/a"])[0]
        self.assertFalse(result.ok)
        self.assertIn("登录", result.message)
        self.assertEqual(session.calls[0][2]["data"], {"url": "https://example.com/a"})

    def test_cookie_json_success(self):
        session = FakeSession([FakeResponse(data={"success": 1, "remain": 7})])
        sub = BaiduCKSubmitter({
            "site": "https://example.com", "credential": "BDUSS=abc",
        }, session=session)
        result = sub.submit(["https://example.com/a"])[0]
        self.assertTrue(result.ok)
        self.assertEqual(result.remain, 7)


class WorkerTests(unittest.TestCase):
    def test_quota_zero_marks_remaining_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "q.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_token", "label": "A",
                "site": "https://example.com", "credential": "tok",
            })
            calls: list[dict] = []

            class QuotaDummy:
                max_batch = 2

                def validate(self):
                    return []

                def chunks(self, urls, size):
                    for i in range(0, len(urls), size):
                        yield urls[i:i + size]

                def submit(self, urls):
                    return [SubmitResult(u, True, "success", 200, "ok", remain=0)
                            for u in urls]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value=""), \
                 patch("core.submit.worker.build_submitter", return_value=QuotaDummy()):
                submit_accounts(
                    db, [account_id],
                    [f"https://example.com/{i}" for i in range(5)],
                    calls.append, threading.Event(),
                )
            items = store.recent_items(10)
            self.assertEqual(len(items), 5)
            self.assertEqual(sum(1 for i in items if i["status"] == "success"), 2)
            self.assertEqual(sum(1 for i in items if i["status"] == "skipped"), 3)
            run = store.runs(1)[0]
            self.assertEqual(run["skipped"], 3)
            done = [c for c in calls if c.get("type") == "done"][0]
            self.assertEqual(done["skipped"], 3)
            store.close()

    def test_ck_shared_egress_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "e.db"
            store = SubmitStore(db)
            one = store.save_account({
                "engine": "baidu_ck", "label": "A", "site": "https://a.com",
                "credential": "BDUSS=a", "proxy_url": "http://1.2.3.4:8080",
                "expected_ip": "1.2.3.4",
            })
            two = store.save_account({
                "engine": "baidu_ck", "label": "B", "site": "https://b.com",
                "credential": "BDUSS=b", "proxy_url": "http://1.2.3.4:8080",
                "expected_ip": "1.2.3.4",
            })
            calls: list[dict] = []

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value="1.2.3.4"), \
                 patch("core.submit.worker.build_submitter") as factory:
                factory.return_value.validate.return_value = []
                factory.return_value.max_batch = 1
                factory.return_value.chunks.side_effect = lambda urls, size: [urls]
                factory.return_value.submit.side_effect = lambda urls: [
                    SubmitResult(u, True, "success", 200, "ok") for u in urls
                ]
                submit_accounts(db, [one, two],
                                ["https://a.com/x", "https://b.com/x"],
                                calls.append, threading.Event())
            logs = " ".join(str(c.get("message", "")) for c in calls)
            self.assertIn("CK 出口未隔离", logs)
            self.assertFalse(any(c.get("account_id") == two and c.get("type") == "account_start"
                                 for c in calls))
            store.close()


class CrossEngineSiteTests(unittest.TestCase):
    def test_same_site_different_engines_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cross.db"
            store = SubmitStore(db)
            baidu = store.save_account({
                "engine": "baidu_token", "label": "Baidu", "site": "https://example.com",
                "credential": "tok",
            })
            bing = store.save_account({
                "engine": "bing", "label": "Bing", "site": "https://example.com",
                "credential": "key",
            })
            calls: list[dict] = []

            class Dummy:
                max_batch = 100

                def validate(self):
                    return []

                def submit(self, urls):
                    return [SubmitResult(u, True, "success", 200, "ok") for u in urls]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value=""), \
                 patch("core.submit.worker.build_submitter", return_value=Dummy()):
                submit_accounts(db, [baidu, bing], ["https://example.com/a"],
                                calls.append, threading.Event())
            done = [c for c in calls if c.get("type") == "done"][0]
            self.assertEqual(done["success"], 2)
            store.close()


class BingTests(unittest.TestCase):
    def test_batches_of_500(self):
        session = FakeSession([FakeResponse(), FakeResponse()])
        sub = BingSubmitter({
            "site": "https://example.com", "credential": "key",
        }, session=session)
        urls = [f"https://example.com/{i}" for i in range(501)]
        results = sub.submit(urls[:500]) + sub.submit(urls[500:])
        self.assertEqual(len(results), 501)
        self.assertTrue(all(r.ok for r in results))
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(len(session.calls[0][2]["json"]["urlList"]), 500)


class IndexNowTests(unittest.TestCase):
    def test_key_check_and_payload(self):
        session = FakeSession([
            FakeResponse(text="abc123"),
            FakeResponse(status_code=200),
        ])
        sub = IndexNowSubmitter({
            "site": "https://example.com", "credential": "abc123",
        }, session=session)
        result = sub.submit(["https://example.com/a"])[0]
        self.assertTrue(result.ok)
        self.assertEqual(session.calls[0][1], "https://example.com/abc123.txt")
        payload = session.calls[1][2]["json"]
        self.assertEqual(payload["host"], "example.com")
        self.assertEqual(payload["key"], "abc123")

    def test_missing_key_file(self):
        session = FakeSession([FakeResponse(status_code=404)])
        sub = IndexNowSubmitter({
            "site": "https://example.com", "credential": "abc123",
        }, session=session)
        result = sub.submit(["https://example.com/a"])[0]
        self.assertFalse(result.ok)
        self.assertIn("key 文件", result.message)
        self.assertEqual(len(session.calls), 1)


class ProxyTests(unittest.TestCase):
    def test_proxy_auth_encoding(self):
        value = proxy_url_for({
            "proxy_url": "http://1.2.3.4:8080",
            "proxy_username": "u@x", "proxy_password": "p:1",
        })
        self.assertEqual(value, "http://u%40x:p%3A1@1.2.3.4:8080")

    def test_proxy_auth_inside_url_is_kept(self):
        value = proxy_url_for({"proxy_url": "socks5://u:p@1.2.3.4:1080"})
        self.assertEqual(value, "socks5://u:p@1.2.3.4:1080")

    def test_egress_mismatch(self):
        session = FakeSession([FakeResponse(text="1.2.3.4")])
        with self.assertRaises(EgressMismatch):
            verify_egress({
                "proxy_url": "http://127.0.0.1:7897",
                "expected_ip": "5.6.7.8",
            }, session)


class StoreTests(unittest.TestCase):
    def test_roundtrip_encrypts_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_ck", "label": "A", "site": "https://example.com",
                "credential": "BDUSS=secret", "proxy_password": "pass",
                "expected_ip": "1.2.3.4",
            })
            raw_conn = sqlite3.connect(str(db))
            raw = raw_conn.execute(
                "SELECT credential, proxy_password FROM submit_accounts WHERE id=?",
                (account_id,),
            ).fetchone()
            raw_conn.close()
            self.assertNotIn("secret", raw[0])
            self.assertNotIn("pass", raw[1])
            account = store.account(account_id)
            self.assertEqual(account["credential"], "BDUSS=secret")
            self.assertEqual(account["proxy_password"], "pass")
            store.close()

    def test_duplicate_site_blocked_in_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            store = SubmitStore(db)
            one = store.save_account({
                "engine": "baidu_token", "label": "A", "site": "https://example.com",
                "credential": "tok",
            })
            two = store.save_account({
                "engine": "baidu_token", "label": "B", "site": "https://example.com",
                "credential": "tok2",
            })
            calls: list[dict] = []

            class Dummy:
                max_batch = 100

                def validate(self):
                    return []

                def chunks(self, urls, size):
                    yield urls

                def submit(self, urls):
                    from core.submit.base import SubmitResult
                    return [SubmitResult(u, True, "success", 200, "ok") for u in urls]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value=""), \
                 patch("core.submit.worker.build_submitter", return_value=Dummy()):
                submit_accounts(db, [one, two], ["https://example.com/a"],
                                calls.append, threading.Event())
            logs = " ".join(str(c.get("message", "")) for c in calls)
            self.assertIn("同一渠道只能选择一个账号", logs)
            store.close()


if __name__ == "__main__":
    unittest.main()


class BaiduCKLoginCheckTests(unittest.TestCase):
    def test_login_check_reports_logged_out(self):
        session = FakeSession([FakeResponse(text="<html>请登录百度账号</html>")])
        sub = BaiduCKSubmitter({
            "site": "https://example.com", "credential": "BDUSS=abc",
        }, session=session)
        with self.assertRaises(ValueError) as ctx:
            sub.check_login()
        self.assertIn("CK 已失效", str(ctx.exception))


class CKPreflightTests(unittest.TestCase):
    def test_expired_ck_skips_all_urls_without_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pre.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_ck", "label": "CK",
                "site": "https://example.com", "credential": "BDUSS=abc",
            })
            calls: list[dict] = []

            class LoginFailDummy:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    raise ValueError("CK 已失效或未登录")

                def submit(self, urls):
                    raise AssertionError("预检失败后不应提交")

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value="1.2.3.4"), \
                 patch("core.submit.worker.build_submitter", return_value=LoginFailDummy()):
                submit_accounts(
                    db, [account_id],
                    ["https://example.com/a", "https://example.com/b"],
                    calls.append, threading.Event(),
                )
            items = store.recent_items(10)
            self.assertEqual(len(items), 2)
            self.assertTrue(all(i["status"] == "skipped" for i in items))
            run = store.runs(1)[0]
            self.assertEqual(run["status"], "failed")
            self.assertEqual(run["skipped"], 2)
            self.assertEqual(store.account(account_id)["status"], "ck_expired")
            store.close()

    def test_captcha_stops_remaining_ck_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cap.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_ck", "label": "CK",
                "site": "https://example.com", "credential": "BDUSS=abc",
            })
            calls: list[list[str]] = []

            class CaptchaDummy:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    calls.append(urls)
                    return [SubmitResult(urls[0], False, "failed", 200,
                                         "触发百度安全验证，请人工处理")]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value="1.2.3.4"), \
                 patch("core.submit.worker.build_submitter", return_value=CaptchaDummy()):
                submit_accounts(
                    db, [account_id],
                    [f"https://example.com/{i}" for i in range(3)],
                    lambda _ev: None, threading.Event(),
                )
            self.assertEqual(len(calls), 1)
            items = store.recent_items(10)
            self.assertEqual(len(items), 3)
            self.assertEqual(sum(1 for i in items if i["status"] == "failed"), 1)
            self.assertEqual(sum(1 for i in items if i["status"] == "skipped"), 2)
            self.assertEqual(store.account(account_id)["status"], "verification")
            store.close()


class WorkerStatusTests(unittest.TestCase):
    def test_egress_mismatch_keeps_ip_mismatch_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "eg.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_ck", "label": "CK",
                "site": "https://example.com", "credential": "BDUSS=abc",
                "proxy_url": "http://127.0.0.1:9001",
                "expected_ip": "203.0.113.11",
            })

            class Dummy:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    raise AssertionError("出口校验失败后不应提交")

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress",
                       side_effect=EgressMismatch("实际出口 IP 不一致")), \
                 patch("core.submit.worker.build_submitter", return_value=Dummy()):
                submit_accounts(db, [account_id], ["https://example.com/a"],
                                lambda _ev: None, threading.Event())
            self.assertEqual(store.account(account_id)["status"], "ip_mismatch")
            items = store.recent_items(10)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["status"], "skipped")
            store.close()


class WorkerAllFailedTests(unittest.TestCase):
    def test_all_failed_marks_account_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "allfail.db"
            store = SubmitStore(db)
            account_id = store.save_account({
                "engine": "baidu_token", "label": "T",
                "site": "https://example.com", "credential": "bad",
            })

            class FailDummy:
                max_batch = 100

                def validate(self):
                    return []

                def submit(self, urls):
                    return [SubmitResult(u, False, "failed", 400, "token 无效") for u in urls]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value=""), \
                 patch("core.submit.worker.build_submitter", return_value=FailDummy()):
                submit_accounts(db, [account_id], ["https://example.com/a"],
                                lambda _ev: None, threading.Event())
            self.assertEqual(store.account(account_id)["status"], "error")
            self.assertEqual(store.runs(1)[0]["status"], "failed")
            store.close()
