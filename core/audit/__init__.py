"""整站抓取审计内核：抓取、解析、规则诊断、报告。

模块划分：
- urls       URL 规范化与同站判断
- parser     容错 HTML 解析（标准库实现，不引第三方）
- fetcher    单页抓取（urllib，支持 gzip/跳转链/计时）
- store      SQLite 结果存储（十万级 URL 不占内存）
- crawler    BFS 抓取调度
- rules      诊断规则
- report     Excel 报告
"""

from .options import CrawlOptions

__all__ = ["CrawlOptions"]
