"""提交执行器：一个账号一个固定会话，切账号时切换它绑定的代理。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import build_submitter
from .base import SubmitResult
from .http import EgressMismatch, ProxyError, build_session, egress_key, verify_egress
from .store import SubmitStore
from .urls import dedupe_urls, same_site, site_host


def _sleep(seconds: float, stop: threading.Event) -> bool:
    """可被停止信号打断的等待。"""
    end = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < end:
        if stop.is_set():
            return False
        time.sleep(max(0.0, min(0.2, end - time.monotonic())))
    return not stop.is_set()


def _interval(engine: str) -> float:
    return 4.0 if engine == "baidu_ck" else 1.0


def _record_skipped(store: SubmitStore, run_id: int, account: dict[str, Any],
                    urls: list[str], reason: str,
                    on_event: Callable[[dict[str, Any]], None]) -> int:
    for url in urls:
        result = SubmitResult(url, False, "skipped", 0, reason)
        store.add_item(run_id, result)
        on_event({
            "type": "item", "account_id": account["id"],
            "label": account.get("label"), "engine": account.get("engine"),
            "url": url, "status": result.status, "http_status": 0,
            "message": reason,
        })
    return len(urls)


def submit_accounts(db_path: Path | str, account_ids: list[int], urls: list[str],
                    on_event: Callable[[dict[str, Any]], None],
                    stop: threading.Event | None = None) -> None:
    stop = stop or threading.Event()
    store = SubmitStore(Path(db_path))
    total_success = total_failed = total_skipped = 0
    try:
        accounts = []
        for account_id in account_ids:
            account = store.account(int(account_id), reveal=True)
            if account:
                accounts.append(account)

        # 同一站点、同一渠道只允许一个账号；不同渠道（如百度 + 必应）可以同时提交。
        seen_sites: set[tuple[str, str]] = set()
        # 多 CK 必须一 CK 一出口；共用代理或共用直连出口时拒绝执行。
        seen_ck_egress: dict[tuple[str, ...], str] = {}
        # 代理配置不同但实际出口相同的情况，在拿到真实 IP 后再拦一次。
        seen_actual_ips: dict[str, str] = {}
        for account in accounts:
            raw_site = str(account.get("site") or "").strip()
            site = site_host(raw_site) or raw_site.lower()
            engine = str(account.get("engine") or "")
            site_key = (engine, site)
            if site_key in seen_sites:
                on_event({"type": "log", "level": "error",
                          "message": f"同一站点在同一渠道只能选择一个账号，已跳过：{site}"})
                continue
            if account.get("engine") == "baidu_ck":
                key = egress_key(account)
                if key in seen_ck_egress:
                    on_event({
                        "type": "log", "level": "error",
                        "message": (
                            f"CK 出口未隔离：{account.get('label') or site} 与 "
                            f"{seen_ck_egress[key]} 共用同一出口，已跳过。"
                            "请为每个 CK 绑定独立代理和期望 IP。"
                        ),
                    })
                    continue
                seen_ck_egress[key] = str(account.get("label") or site)
            seen_sites.add(site_key)
            if stop.is_set():
                break
            on_event({"type": "account_start", "account_id": account["id"],
                      "label": account.get("label") or account.get("site"),
                      "engine": account.get("engine")})
            matched = [u for u in urls if same_site(u, account.get("site", ""))]
            good, skipped = dedupe_urls(matched)
            total_skipped += len(skipped)
            for raw, reason in skipped:
                on_event({"type": "log", "level": "warn",
                          "message": f"跳过 {raw}：{reason}"})
            if not good:
                on_event({"type": "account_done", "account_id": account["id"],
                          "success": 0, "failed": 0, "skipped": len(skipped),
                          "message": "没有匹配该站点域名的 URL"})
                continue

            run_id = store.create_run(account, len(good))
            success = failed = skipped_count = 0
            message = ""
            quota_hit = False
            try:
                session = build_session(account)
                actual_ip = verify_egress(account, session)
                if actual_ip:
                    if account.get("engine") == "baidu_ck":
                        other = seen_actual_ips.get(actual_ip)
                        if other:
                            raise EgressMismatch(
                                f"CK 出口未隔离：{account.get('label') or account.get('site')} "
                                f"与 {other} 实际出口相同（{actual_ip}），已跳过"
                            )
                        seen_actual_ips[actual_ip] = str(
                            account.get('label') or account.get('site') or account.get('id')
                        )
                    on_event({"type": "log", "level": "info",
                              "message": f"{account.get('label')} 出口 IP：{actual_ip}"})
                submitter = build_submitter(account, session=session)
                errors = submitter.validate()
                if errors:
                    raise ValueError("；".join(errors))

                batch_size = max(1, int(submitter.max_batch))
                for position in range(0, len(good), batch_size):
                    chunk = good[position:position + batch_size]
                    if stop.is_set() or quota_hit:
                        reason = "用户停止" if stop.is_set() else "百度配额已用完，未提交"
                        skipped_count += _record_skipped(
                            store, run_id, account, chunk, reason, on_event
                        )
                        continue
                    results = submitter.submit(chunk)
                    remain = None
                    for result in results:
                        remain = result.remain if result.remain is not None else remain
                        store.add_item(run_id, result)
                        if result.status == "success":
                            success += 1
                        elif result.status == "skipped":
                            skipped_count += 1
                        else:
                            failed += 1
                        on_event({"type": "item", "account_id": account["id"],
                                  "label": account.get("label"),
                                  "engine": account.get("engine"),
                                  "url": result.url, "status": result.status,
                                  "http_status": result.http_status,
                                  "message": result.message})
                    if remain is not None:
                        if remain <= 0:
                            quota_hit = True
                            store.set_status(account["id"], "quota", remain=0, checked=False)
                        else:
                            store.set_status(account["id"], "ready", remain=remain, checked=False)
                    if not _sleep(_interval(str(account.get("engine"))), stop):
                        break
            except EgressMismatch as exc:
                message = str(exc)
                store.set_status(account["id"], "ip_mismatch")
                on_event({"type": "log", "level": "error", "message": message})
            except ProxyError as exc:
                message = str(exc)
                store.set_status(account["id"], "proxy_error")
                on_event({"type": "log", "level": "error", "message": message})
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                store.set_status(account["id"], "error")
                on_event({"type": "log", "level": "error", "message": message})

            if stop.is_set():
                run_status = "stopped"
            elif quota_hit:
                run_status = "partial" if success else "failed"
                message = message or "百度配额已用完，剩余 URL 未提交"
            elif failed and success:
                run_status = "partial"
            elif failed and not success:
                run_status = "failed"
            else:
                run_status = "completed"
            store.finish_run(run_id, run_status, len(good), success, failed,
                             skipped_count, message)
            if message and ("CK" in message or "登录" in message):
                store.set_status(account["id"], "ck_expired")
            elif message and not quota_hit:
                store.set_status(account["id"], "error")
            elif not quota_hit:
                store.set_status(account["id"], "ready")
            total_success += success
            total_failed += failed
            total_skipped += skipped_count
            on_event({"type": "account_done", "account_id": account["id"],
                      "success": success, "failed": failed, "skipped": skipped_count,
                      "message": message})
        on_event({"type": "done", "success": total_success, "failed": total_failed,
                  "skipped": total_skipped, "stopped": stop.is_set()})
    finally:
        store.close()
