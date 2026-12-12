from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.submit.base import SubmitResult
from core.submit.store import SubmitStore
from core.submit.worker import submit_accounts


class AutoSwitchTests(unittest.TestCase):
    def _accounts(self, db: Path, count: int = 2):
        store = SubmitStore(db)
        ids = []
        for index in range(count):
            ids.append(store.save_account({
                "engine": "baidu_ck",
                "label": f"CK-{index + 1}",
                "site": "https://example.com",
                "credential": f"BDUSS=ck{index + 1}",
                "proxy_url": f"http://127.0.0.1:{9100 + index}",
                "expected_ip": f"203.0.113.{11 + index}",
            }))
        store.close()
        return ids

    def test_quota_switches_to_next_ck(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "auto.db"
            ids = self._accounts(db)
            calls: list[tuple[str, str]] = []
            events: list[dict] = []

            class QuotaCK:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    calls.append(("A", urls[0]))
                    return [SubmitResult(urls[0], False, "failed", 200,
                                         "今日提交量已达上限", remain=0)]

            class GoodCK:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    calls.append(("B", urls[0]))
                    return [SubmitResult(urls[0], True, "success", 200, "已提交")]

            def factory(account, session=None):
                return QuotaCK() if account.get("label") == "CK-1" else GoodCK()

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress",
                       side_effect=lambda account, session: account.get("expected_ip")), \
                 patch("core.submit.worker.build_submitter", side_effect=factory):
                submit_accounts(
                    db, ids, [f"https://example.com/{i}" for i in range(3)],
                    events.append, threading.Event(), auto_switch_ck=True,
                )

            self.assertEqual(len([c for c in calls if c[0] == "A"]), 1)
            self.assertEqual(len([c for c in calls if c[0] == "B"]), 3)
            done = [e for e in events if e.get("type") == "done"][0]
            self.assertEqual(done["success"], 3)
            self.assertEqual(done["failed"], 1)
            self.assertEqual(done["skipped"], 0)
            store = SubmitStore(db)
            self.assertEqual(store.account(ids[0])["status"], "quota")
            self.assertEqual(store.account(ids[1])["status"], "ready")
            store.close()

    def test_invalid_ck_switches_without_submitting(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "expired.db"
            ids = self._accounts(db)
            calls: list[str] = []
            events: list[dict] = []

            class ExpiredCK:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    raise ValueError("CK 已失效或未登录")

                def submit(self, urls):
                    raise AssertionError("CK 失效后不应提交")

            class GoodCK:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    calls.append(urls[0])
                    return [SubmitResult(urls[0], True, "success", 200, "已提交")]

            def factory(account, session=None):
                return ExpiredCK() if account.get("label") == "CK-1" else GoodCK()

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress",
                       side_effect=lambda account, session: account.get("expected_ip")), \
                 patch("core.submit.worker.build_submitter", side_effect=factory):
                submit_accounts(
                    db, ids, ["https://example.com/a", "https://example.com/b"],
                    events.append, threading.Event(), auto_switch_ck=True,
                )

            self.assertEqual(len(calls), 2)
            done = [e for e in events if e.get("type") == "done"][0]
            self.assertEqual(done["success"], 2)
            self.assertEqual(done["failed"], 0)
            store = SubmitStore(db)
            self.assertEqual(store.account(ids[0])["status"], "ck_expired")
            self.assertEqual(store.account(ids[1])["status"], "ready")
            store.close()

    def test_all_ck_quota_marks_remaining_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "allquota.db"
            ids = self._accounts(db)
            events: list[dict] = []

            class QuotaCK:
                max_batch = 1

                def validate(self):
                    return []

                def check_login(self):
                    return "CK 登录态可用"

                def submit(self, urls):
                    return [SubmitResult(urls[0], False, "failed", 200,
                                         "今日提交量已达上限", remain=0)]

            with patch("core.submit.worker.build_session", return_value=object()), \
                 patch("core.submit.worker.verify_egress",
                       side_effect=lambda account, session: account.get("expected_ip")), \
                 patch("core.submit.worker.build_submitter", return_value=QuotaCK()):
                submit_accounts(
                    db, ids, [f"https://example.com/{i}" for i in range(3)],
                    events.append, threading.Event(), auto_switch_ck=True,
                )

            done = [e for e in events if e.get("type") == "done"][0]
            self.assertEqual(done["success"], 0)
            self.assertEqual(done["skipped"], 3)
            store = SubmitStore(db)
            items = store.recent_items(20)
            self.assertEqual(sum(1 for i in items if i["status"] == "skipped"), 3)
            store.close()


if __name__ == "__main__":
    unittest.main()
