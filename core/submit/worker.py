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


_CK_FATAL_MARKERS = ("CK 失效", "CK 已失效", "登录", "验证码", "安全验证")


def _ck_fatal(message: str) -> bool:
    """百度 CK 登录失效或触发安全验证后，继续提交只会重复失败。"""
    return any(marker in (message or "") for marker in _CK_FATAL_MARKERS)


def _status_for_message(message: str) -> str:
    text = message or ""
    if "CK" in text or "登录" in text:
        return "ck_expired"
    if "验证码" in text or "安全验证" in text:
        return "verification"
    return "error"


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


def _submit_sequential(db_path: Path | str, account_ids: list[int], urls: list[str],
                       on_event: Callable[[dict[str, Any]], None],
                       stop: threading.Event | None = None,
                       emit_done: bool = True) -> tuple[int, int, int]:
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
            processed = 0
            message = ""
            error_status = ""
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

                # CK 先做一次登录态预检，失效时不要拿每条 URL 去撞 4 秒间隔。
                check_login = getattr(submitter, "check_login", None)
                if account.get("engine") == "baidu_ck" and callable(check_login):
                    login_message = str(check_login() or "CK 登录态可用")
                    on_event({"type": "log", "level": "info", "message": login_message})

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
                    fatal_reason = ""
                    for result in results:
                        processed += 1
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
                        if account.get("engine") == "baidu_ck" and _ck_fatal(result.message):
                            fatal_reason = result.message or "CK 需要人工处理"
                    if fatal_reason:
                        remaining = good[position + len(chunk):]
                        if remaining:
                            skipped_count += _record_skipped(
                                store, run_id, account, remaining, fatal_reason, on_event
                            )
                        message = fatal_reason
                        error_status = _status_for_message(fatal_reason)
                        break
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
                error_status = "ip_mismatch"
                on_event({"type": "log", "level": "error", "message": message})
                if processed == 0 and good:
                    skipped_count += _record_skipped(
                        store, run_id, account, good, message, on_event
                    )
            except ProxyError as exc:
                message = str(exc)
                error_status = "proxy_error"
                on_event({"type": "log", "level": "error", "message": message})
                if processed == 0 and good:
                    skipped_count += _record_skipped(
                        store, run_id, account, good, message, on_event
                    )
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                error_status = _status_for_message(message)
                on_event({"type": "log", "level": "error", "message": message})
                if processed == 0 and good:
                    skipped_count += _record_skipped(
                        store, run_id, account, good, message, on_event
                    )

            if stop.is_set():
                run_status = "stopped"
            elif quota_hit:
                run_status = "partial" if success else "failed"
                message = message or "百度配额已用完，剩余 URL 未提交"
            elif failed and success:
                run_status = "partial"
            elif (failed or skipped_count) and not success:
                run_status = "failed"
            else:
                run_status = "completed"
            store.finish_run(run_id, run_status, len(good), success, failed,
                             skipped_count, message)
            if error_status:
                store.set_status(account["id"], error_status)
            elif not quota_hit:
                if failed and not success and not stop.is_set():
                    store.set_status(account["id"], "error")
                else:
                    store.set_status(account["id"], "ready")
            total_success += success
            total_failed += failed
            total_skipped += skipped_count
            on_event({"type": "account_done", "account_id": account["id"],
                      "success": success, "failed": failed, "skipped": skipped_count,
                      "message": message})
        if emit_done:
            on_event({"type": "done", "success": total_success, "failed": total_failed,
                      "skipped": total_skipped, "stopped": stop.is_set()})
    finally:
        store.close()
    return total_success, total_failed, total_skipped


def submit_accounts(db_path: Path | str, account_ids: list[int], urls: list[str],
                    on_event: Callable[[dict[str, Any]], None],
                    stop: threading.Event | None = None,
                    auto_switch_ck: bool = False) -> tuple[int, int, int]:
    """提交入口；auto_switch_ck=True 时同一站点的多个 CK 按顺序接力。"""
    if not auto_switch_ck:
        return _submit_sequential(db_path, account_ids, urls, on_event, stop)
    return _submit_ck_auto(db_path, account_ids, urls, on_event, stop)


def _run_ck_attempt(store: SubmitStore, account: dict[str, Any], urls: list[str],
                    on_event: Callable[[dict[str, Any]], None],
                    stop: threading.Event, seen_actual_ips: dict[str, str]
                    ) -> tuple[list[str], int, int, str]:
    """用一个 CK 尝试一批 URL；返回 (需要交给下一个 CK 的 URL, 成功, 失败, 说明)。"""
    label = str(account.get("label") or account.get("site") or account.get("id"))
    on_event({"type": "account_start", "account_id": account["id"],
              "label": label, "engine": account.get("engine")})
    run_id: int | None = None
    success = failed = attempted = 0
    remaining = list(urls)
    next_index = 0
    message = ""
    error_status = ""
    quota_hit = False
    try:
        session = build_session(account)
        actual_ip = verify_egress(account, session)
        if actual_ip:
            other = seen_actual_ips.get(actual_ip)
            if other:
                raise EgressMismatch(
                    f"CK 出口未隔离：{label} 与 {other} 实际出口相同（{actual_ip}），已跳过"
                )
            seen_actual_ips[actual_ip] = label
            on_event({"type": "log", "level": "info",
                      "message": f"{label} 出口 IP：{actual_ip}"})
        submitter = build_submitter(account, session=session)
        errors = submitter.validate()
        if errors:
            raise ValueError("；".join(errors))
        check_login = getattr(submitter, "check_login", None)
        if callable(check_login):
            login_message = str(check_login() or "CK 登录态可用")
            on_event({"type": "log", "level": "info", "message": login_message})

        for index, url in enumerate(urls):
            next_index = index
            if stop.is_set():
                remaining = urls[index:]
                message = "用户停止"
                break
            if run_id is None:
                run_id = store.create_run(account, len(urls))
            attempted += 1
            result = submitter.submit([url])[0]
            store.add_item(run_id, result)
            on_event({"type": "item", "account_id": account["id"], "label": label,
                      "engine": account.get("engine"), "url": result.url,
                      "status": result.status, "http_status": result.http_status,
                      "message": result.message})
            if result.status == "success":
                success += 1
                next_index = index + 1
                continue
            failed += 1
            next_index = index + 1
            if _ck_fatal(result.message):
                error_status = _status_for_message(result.message)
                message = result.message or "CK 需要人工处理"
                remaining = urls[index:]
                break
            if result.remain is not None and result.remain <= 0:
                quota_hit = True
                message = result.message or "百度配额已用完"
                remaining = urls[index:]
                break
        else:
            remaining = []
    except EgressMismatch as exc:
        message = str(exc)
        error_status = "ip_mismatch"
        remaining = urls[next_index:]
        on_event({"type": "log", "level": "error", "message": message})
    except ProxyError as exc:
        message = str(exc)
        error_status = "proxy_error"
        remaining = urls[next_index:]
        on_event({"type": "log", "level": "error", "message": message})
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        error_status = _status_for_message(message)
        remaining = urls[next_index:]
        on_event({"type": "log", "level": "error", "message": message})

    if run_id is not None:
        if stop.is_set():
            run_status = "stopped"
        elif remaining:
            run_status = "partial" if success else "failed"
        elif failed and success:
            run_status = "partial"
        elif failed and not success:
            run_status = "failed"
        else:
            run_status = "completed"
        store.finish_run(run_id, run_status, attempted, success, failed, 0, message)

    if error_status:
        store.set_status(account["id"], error_status)
    elif quota_hit:
        store.set_status(account["id"], "quota", remain=0, checked=False)
    elif run_id is not None:
        if failed and not success and not stop.is_set():
            store.set_status(account["id"], "error")
        else:
            store.set_status(account["id"], "ready")

    on_event({"type": "account_done", "account_id": account["id"],
              "success": success, "failed": failed, "skipped": 0,
              "message": message})
    return remaining, success, failed, message


def _submit_ck_auto(db_path: Path | str, account_ids: list[int], urls: list[str],
                    on_event: Callable[[dict[str, Any]], None],
                    stop: threading.Event | None = None) -> tuple[int, int, int]:
    stop = stop or threading.Event()
    store = SubmitStore(Path(db_path))
    total_success = total_failed = total_skipped = 0
    try:
        accounts: list[dict[str, Any]] = []
        for account_id in account_ids:
            account = store.account(int(account_id), reveal=True)
            if account:
                accounts.append(account)

        ck_accounts = [a for a in accounts if a.get("engine") == "baidu_ck"]
        others = [a for a in accounts if a.get("engine") != "baidu_ck"]
        if others:
            s, f, k = _submit_sequential(
                db_path, [int(a["id"]) for a in others], urls, on_event, stop,
                emit_done=False,
            )
            total_success += s
            total_failed += f
            total_skipped += k

        pools: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for account in ck_accounts:
            host = site_host(str(account.get("site") or ""))
            if not host:
                on_event({"type": "log", "level": "warn",
                          "message": f"跳过 CK {account.get('label') or account.get('id')}：站点为空"})
                continue
            if host not in pools:
                pools[host] = []
                order.append(host)
            pools[host].append(account)

        for host in order:
            pool = pools[host]
            valid: list[dict[str, Any]] = []
            seen_egress: dict[tuple[str, ...], str] = {}
            for account in pool:
                label = str(account.get("label") or account.get("site") or account.get("id"))
                key = egress_key(account)
                if key in seen_egress:
                    message = (
                        f"CK 出口未隔离：{label} 与 {seen_egress[key]} 共用同一出口，已跳过"
                    )
                    store.set_status(account["id"], "ip_mismatch")
                    on_event({"type": "log", "level": "error", "message": message})
                    continue
                seen_egress[key] = label
                valid.append(account)
            if not valid:
                continue

            matched = [u for u in urls if same_site(u, pool[0].get("site", ""))]
            good, skipped = dedupe_urls(matched)
            total_skipped += len(skipped)
            for raw, reason in skipped:
                on_event({"type": "log", "level": "warn",
                          "message": f"跳过 {raw}：{reason}"})
            if not good:
                continue

            remaining = good
            last_account: dict[str, Any] | None = None
            seen_actual_ips: dict[str, str] = {}
            for index, account in enumerate(valid):
                if stop.is_set() or not remaining:
                    break
                if index > 0:
                    on_event({
                        "type": "log", "level": "warn",
                        "message": (
                            f"切换 CK：{account.get('label') or account.get('site')}，"
                            f"剩余 {len(remaining)} 条 URL"
                        ),
                    })
                remaining, s, f, msg = _run_ck_attempt(
                    store, account, remaining, on_event, stop, seen_actual_ips
                )
                total_success += s
                total_failed += f
                last_account = account
                if remaining and not stop.is_set():
                    on_event({
                        "type": "log", "level": "warn",
                        "message": (
                            f"{account.get('label') or account.get('site')} 未完成：{msg or '需要切换 CK'}"
                        ),
                    })

            if remaining:
                owner = last_account or valid[0]
                reason = "用户停止" if stop.is_set() else "所有 CK 均不可用或配额用完"
                run_id = store.create_run(owner, len(remaining))
                skipped_count = _record_skipped(
                    store, run_id, owner, remaining, reason, on_event
                )
                store.finish_run(
                    run_id, "stopped" if stop.is_set() else "failed",
                    len(remaining), 0, 0, skipped_count, reason,
                )
                total_skipped += skipped_count

        on_event({"type": "done", "success": total_success, "failed": total_failed,
                  "skipped": total_skipped, "stopped": stop.is_set()})
    finally:
        store.close()
    return total_success, total_failed, total_skipped
