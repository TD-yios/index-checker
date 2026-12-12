from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.library import KeywordLibrary
from core.query_history import change_counts, describe_change, diff_results


def event(brand: str, keyword: str, engine: str, status: str,
          rank: str | int = "", summary: str = "") -> dict:
    return {
        "brand": brand,
        "keyword": keyword,
        "engine": engine,
        "engine_label": engine.upper(),
        "target_url": "https://example.com/",
        "status": status,
        "summary": summary or status,
        "hit_count": 1 if status == "hit" else 0,
        "natural_global_rank": rank,
    }


class QueryHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.lib = KeywordLibrary(Path(self.tmp.name) / "library.db")

    def tearDown(self) -> None:
        self.lib.conn.close()
        self.tmp.cleanup()

    def test_run_lifecycle_and_upsert(self) -> None:
        run_id = self.lib.start_query_run(2, 1, 2, str(Path(self.tmp.name) / "out"), ["baidu"])
        self.assertGreater(run_id, 0)
        self.lib.record_query_result(run_id, event("品牌A", "词1", "baidu", "hit", 3))
        self.lib.record_query_result(run_id, event("品牌A", "词2", "baidu", "miss"))
        self.lib.record_query_result(run_id, event("品牌A", "词1", "baidu", "hit", 2))
        results = self.lib.query_run_results(run_id)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["natural_global_rank"], "2")

        self.lib.finish_query_run(run_id, "completed")
        runs = self.lib.query_runs()
        self.assertEqual(runs[0]["status"], "completed")
        self.assertEqual(runs[0]["hit_count"], 1)
        self.assertEqual(runs[0]["miss_count"], 1)
        self.assertEqual(runs[0]["result_count"], 2)

    def test_diff_results_labels(self) -> None:
        previous = [
            event("品牌A", "上升", "baidu", "hit", 10),
            event("品牌A", "掉收录", "baidu", "hit", 5),
            event("品牌A", "新收录", "baidu", "miss"),
            event("品牌A", "恢复", "baidu", "error"),
            event("品牌A", "异常", "baidu", "hit", 1),
        ]
        current = [
            event("品牌A", "上升", "baidu", "hit", 3),
            event("品牌A", "掉收录", "baidu", "miss"),
            event("品牌A", "新收录", "baidu", "hit", 8),
            event("品牌A", "恢复", "baidu", "hit", 2),
            event("品牌A", "异常", "baidu", "error"),
        ]
        rows = diff_results(current, previous)
        labels = {r["keyword"]: r["change"] for r in rows}
        self.assertEqual(labels["上升"], "上升 7 位")
        self.assertEqual(labels["掉收录"], "掉收录")
        self.assertEqual(labels["新收录"], "新收录")
        self.assertEqual(labels["恢复"], "恢复命中")
        self.assertEqual(labels["异常"], "本次异常")
        counts = change_counts(rows)
        self.assertEqual(counts["up"], 1)
        self.assertEqual(counts["lost"], 1)
        self.assertEqual(counts["new"], 2)
        self.assertEqual(counts["error"], 1)
        self.assertEqual(describe_change(event("X", "Y", "baidu", "hit", 1), None), "首次命中")

    def test_stale_running_is_interrupted(self) -> None:
        run_id = self.lib.start_query_run(1, 1, 1, "", ["baidu"])
        changed = self.lib.reset_stale_query_runs()
        self.assertEqual(changed, 1)
        run = self.lib.query_runs()[0]
        self.assertEqual(run["id"], run_id)
        self.assertEqual(run["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
