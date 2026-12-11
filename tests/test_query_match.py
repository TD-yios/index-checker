# -*- coding: utf-8 -*-
# 查询判定：只查自然排名 + 锁定具体链接的回归测试。
import unittest

from core.config import JobConfig, normalize_url_key
from core.checker import _job_tasks
from core.engines import ResultItem, judge_hit


def item(url, kind="organic", rank=1):
    return ResultItem(kind=kind, rank=rank, href="", real_url=url, title="",
                      extra_urls=[], links=[], display="", pos="", hit_id="h1")


class NormalizeUrlKeyTest(unittest.TestCase):
    def test_scheme_and_www_ignored(self):
        self.assertEqual(normalize_url_key("http://www.Example.com/a/"),
                         normalize_url_key("https://example.com/a"))

    def test_query_and_anchor_ignored(self):
        self.assertEqual(normalize_url_key("https://a.com/p?id=3#x"),
                         normalize_url_key("https://a.com/p"))

    def test_home_and_sub_path_distinct(self):
        self.assertNotEqual(normalize_url_key("https://a.com/"),
                            normalize_url_key("https://a.com/news"))

    def test_empty(self):
        self.assertEqual(normalize_url_key(""), "")


class JudgeHitDomainTest(unittest.TestCase):
    def test_domain_mode_accepts_any_page(self):
        ok, url = judge_hit(item("https://www.example.com/news/1"), "example.com", "baidu")
        self.assertTrue(ok)
        self.assertIn("example.com", url)

    def test_domain_mode_accepts_subdomain(self):
        ok, _ = judge_hit(item("https://shop.example.com/x"), "example.com", "baidu")
        self.assertTrue(ok)

    def test_domain_mode_rejects_other_site(self):
        ok, _ = judge_hit(item("https://other-site.test/"), "example.com", "baidu")
        self.assertFalse(ok)


class JudgeHitExactTest(unittest.TestCase):
    target = normalize_url_key("https://example.com/products/plus")

    def test_same_page_with_query_hits(self):
        ok, url = judge_hit(item("https://www.example.com/products/plus/?utm=1"),
                            "example.com", "baidu", self.target)
        self.assertTrue(ok)
        self.assertIn("products/plus", url)

    def test_homepage_no_longer_hits(self):
        ok, _ = judge_hit(item("https://example.com/"), "example.com",
                          "baidu", self.target)
        self.assertFalse(ok)

    def test_other_path_no_longer_hits(self):
        ok, _ = judge_hit(item("https://example.com/products/other"), "example.com",
                          "baidu", self.target)
        self.assertFalse(ok)


class JobConfigTest(unittest.TestCase):
    def test_defaults_off(self):
        cfg = JobConfig()
        self.assertFalse(cfg.organic_only)
        self.assertFalse(cfg.lock_target_url)

    def test_from_dict_reads_switches(self):
        cfg = JobConfig.from_dict({"organic_only": True, "lock_target_url": True})
        self.assertTrue(cfg.organic_only)
        self.assertTrue(cfg.lock_target_url)


class JobTasksTest(unittest.TestCase):
    def test_exact_url_only_when_locked(self):
        cfg = JobConfig(tasks=[{"brand": "示例", "keyword": "示例电池",
                                "target_url": "https://example.com/products/plus"}])
        self.assertEqual(_job_tasks(cfg)[0]["exact_url"], "")
        cfg.lock_target_url = True
        self.assertEqual(_job_tasks(cfg)[0]["exact_url"], "example.com/products/plus")


if __name__ == "__main__":
    unittest.main()
