from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.submit.baidu import BaiduCKSubmitter
from core.submit.base import SubmitResult
from core.submit.store import SubmitStore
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
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)


class BaiduCKStatusTests(unittest.TestCase):
    def test_daily_quota_sets_remain_zero(self):
        session = FakeSession([FakeResponse(data={
            "status": 4, "msg": "您今日的链接提交量已达上限",
        })])
        sub = BaiduCKSubmitter({
            "site": "https://example.com", "credential": "BDUSS=abc",
        }, session=session)
        result = sub.submit(["https://example.com/a"])[0]
        self.assertFalse(result.ok)
        self.assertEqual(result.remain, 0)
        self.assertIn("上限", result.message)

    def test_chinese_url_status_is_success(self):
        session = FakeSession([FakeResponse(data={"status": 6, "remain": 8})])
        sub = BaiduCKSubmitter({
            "site": "https://example.com", "credential": "BDUSS=abc",
        }, session=session)
        result = sub.submit(["https://example.com/中文"])[0]
        self.assertTrue(result.ok)
        self.assertEqual(result.remain, 8)


class CKEgressIsolationTests(unittest.TestCase):
    def test_same_actual_ip_is_rejected(self):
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
                "credential": "BDUSS=b", "proxy_url": "http://5.6.7.8:8080",
                "expected_ip": "1.2.3.4",
            })
            calls: list[dict] = []

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress", return_value="1.2.3.4"), \
                 patch("core.submit.worker.build_submitter") as factory:
                factory.return_value.validate.return_value = []
                factory.return_value.max_batch = 1
                factory.return_value.submit.side_effect = lambda urls: [
                    SubmitResult(u, True, "success", 200, "ok") for u in urls
                ]
                submit_accounts(db, [one, two],
                                ["https://a.com/x", "https://b.com/x"],
                                calls.append, threading.Event())

            logs = " ".join(str(c.get("message", "")) for c in calls)
            self.assertIn("实际出口相同", logs)
            self.assertEqual(
                sum(1 for c in calls if c.get("type") == "item" and c.get("status") == "success"),
                1,
            )
            store.close()


if __name__ == "__main__":
    unittest.main()


def test_indexnow_key_generate_and_write(tmp_path):
    from core.submit.indexnow import new_key, write_key_file

    key = new_key()
    assert len(key) == 32 and key.isalnum() and key.islower()

    target = write_key_file(tmp_path / "demo", key)
    saved = Path(target)
    assert saved.suffix == ".txt"
    assert saved.read_text(encoding="utf-8").strip() == key
