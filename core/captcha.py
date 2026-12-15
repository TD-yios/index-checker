"""验证码识别：本地 ddddocr 优先，打码平台兜底，都失败才回落人工等待。

设计要点
- 与具体引擎解耦：页面适配器只负责「找到验证码图片 + 填入答案 + 提交」，
  识别统一走 solve_image()，换平台不影响页面逻辑。
- 平台只认两种协议：图鉴（ttshitu）与云码（jfbym），都是 JSON 接口。
- 凭据从 JobConfig 或环境变量读取，日志里不打印。
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request
from dataclasses import dataclass

TT_URL = "http://api.ttshitu.com/predict"
YM_URL = "http://api.jfbym.com/api/YmServer/customApi"

# 图鉴常用类目：3=4~6 位字母数字，1=纯数字，7=中文
TT_TYPEID_LETTER_NUM = 3
# 云码常用类目：10110=通用 4~6 位字母数字
YM_TYPEID_LETTER_NUM = "10110"


class CaptchaError(RuntimeError):
    pass


def _post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json;charset=utf-8"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except Exception as exc:  # 平台偶发返回 HTML
        raise CaptchaError(f"平台返回无法解析：{body[:120]}") from exc


def solve_ttshitu(png: bytes, user: str, password: str, typeid: int = TT_TYPEID_LETTER_NUM) -> str:
    """图鉴打码：返回识别文本。"""
    if not user or not password:
        raise CaptchaError("图鉴账号或密码为空")
    payload = {
        "username": user,
        "password": password,
        "typeid": int(typeid),
        "image": base64.b64encode(png).decode("ascii"),
    }
    data = _post_json(TT_URL, payload)
    if not data.get("success"):
        raise CaptchaError(str(data.get("message") or "图鉴识别失败"))
    return str((data.get("data") or {}).get("result") or "").strip()


def solve_yunma(png: bytes, token: str, typeid: str = YM_TYPEID_LETTER_NUM) -> str:
    """云码打码：token 即控制台里的「令牌」。"""
    if not token:
        raise CaptchaError("云码令牌为空")
    payload = {
        "token": token,
        "type": str(typeid),
        "image": base64.b64encode(png).decode("ascii"),
    }
    data = _post_json(YM_URL, payload)
    if int(data.get("code") or -1) != 10000:
        raise CaptchaError(str(data.get("msg") or "云码识别失败"))
    return str((data.get("data") or {}).get("data") or "").strip()


def solve_local(png: bytes) -> str:
    """本地 ddddocr 识别，未安装则抛错由上层跳过。"""
    try:
        import ddddocr  # type: ignore
    except Exception as exc:
        raise CaptchaError("未安装 ddddocr（pip install ddddocr）") from exc
    ocr = ddddocr.DdddOcr(show_ad=False)
    return str(ocr.classification(png) or "").strip()


@dataclass
class SolverConfig:
    mode: str = "none"        # none / platform / auto（auto=本地优先，平台兜底）
    platform: str = "ttshitu"  # ttshitu / yunma
    user: str = ""
    password: str = ""
    typeid: str = ""          # 留空用默认类目

    @staticmethod
    def from_job(cfg) -> "SolverConfig":
        mode = str(getattr(cfg, "captcha_solver", "none") or "none").lower()
        plat = str(getattr(cfg, "captcha_platform", "ttshitu") or "ttshitu").lower()
        user = str(getattr(cfg, "captcha_user", "") or os.environ.get("CAPTCHA_USER", "")).strip()
        pwd = str(getattr(cfg, "captcha_pass", "") or os.environ.get("CAPTCHA_PASS", "")).strip()
        typeid = str(getattr(cfg, "captcha_typeid", "") or "").strip()
        return SolverConfig(mode=mode, platform=plat, user=user, password=pwd, typeid=typeid)

    @property
    def ready(self) -> bool:
        if self.mode == "none":
            return False
        if self.mode == "auto":
            return True
        if self.platform == "yunma":
            return bool(self.user or self.password)
        return bool(self.user and self.password)


def solve_image(png: bytes, sc: SolverConfig) -> tuple[str, str]:
    """返回 (识别文本, 来源)。来源用于日志区分 local / ttshitu / yunma。"""
    errors: list[str] = []
    if sc.mode == "auto":
        try:
            text = solve_local(png)
            if text:
                return text, "local"
        except CaptchaError as exc:
            errors.append(str(exc))
    if sc.platform == "yunma":
        text = solve_yunma(png, sc.user or sc.password,
                           sc.typeid or YM_TYPEID_LETTER_NUM)
        return text, "yunma"
    text = solve_ttshitu(png, sc.user, sc.password,
                         int(sc.typeid) if sc.typeid.isdigit() else TT_TYPEID_LETTER_NUM)
    if not text and errors:
        raise CaptchaError("；".join(errors))
    return text, "ttshitu"


# ---------------- 页面适配：百度安全验证 ----------------
_IMG_SELECTORS = ["img#vcodeImg", "img.vcode-img", "form img", "img"]
_INPUT_SELECTORS = ["input#vcodeInput", "input.input-area", "input[type=text]", "input"]
_SUBMIT_TEXTS = ["确定", "提交", "验证", "确认"]


def _pick_frame(page):
    """百度安全验证常在 iframe 里，优先取 wappass/captcha 的 frame。"""
    for frame in page.frames:
        url = (frame.url or "").lower()
        if "wappass" in url or "captcha" in url:
            return frame
    return page.main_frame


def _first(frame, selectors):
    for sel in selectors:
        try:
            el = frame.query_selector(sel)
        except Exception:
            el = None
        if el:
            return el, sel
    return None, ""


def solve_baidu(page, sc: SolverConfig, emit=None) -> str:
    """在百度安全验证页上完成一次识别与提交，返回识别文本（失败抛 CaptchaError）。"""
    frame = _pick_frame(page)
    img, img_sel = _first(frame, _IMG_SELECTORS)
    if img is None:
        raise CaptchaError("页面上没找到验证码图片")
    shot = img.screenshot()
    text, source = solve_image(shot, sc)
    if not text:
        raise CaptchaError(f"{source} 返回空结果")
    box, box_sel = _first(frame, _INPUT_SELECTORS)
    if box is None:
        raise CaptchaError("没找到验证码输入框")
    box.fill(text)
    submitted = False
    for label in _SUBMIT_TEXTS:
        try:
            btn = frame.query_selector(f"text={label}")
        except Exception:
            btn = None
        if btn:
            btn.click()
            submitted = True
            break
    if not submitted:
        try:
            box.press("Enter")
        except Exception:
            pass
    page.wait_for_timeout(2500)
    if emit:
        emit({"type": "log", "level": "info",
              "message": f"验证码由 {source} 识别为「{text}」（图 {img_sel} / 框 {box_sel}），已提交"})
    return text


def selftest() -> int:
    """命令行自检：只验证平台连通与凭据，不碰浏览器。"""
    import argparse
    import pathlib

    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", default=os.environ.get("CAPTCHA_PLATFORM", "ttshitu"))
    ap.add_argument("--user", default=os.environ.get("CAPTCHA_USER", ""))
    ap.add_argument("--password", default=os.environ.get("CAPTCHA_PASS", ""))
    ap.add_argument("--typeid", default="")
    ap.add_argument("--image", default="")
    args = ap.parse_args()

    sc = SolverConfig(mode="platform", platform=args.platform, user=args.user,
                      password=args.password, typeid=args.typeid)
    if not sc.ready:
        print("缺少凭据：请传 --user/--password，或设置 CAPTCHA_USER / CAPTCHA_PASS")
        return 2
    if args.image:
        png = pathlib.Path(args.image).read_bytes()
    else:
        # 1x1 白图，只用于验证协议连通；识别结果无意义
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/QF+Gk1WAAAAAElFTkSuQmCC"
        )
    try:
        text, source = solve_image(png, sc)
        print(f"platform={source} 连通成功，返回：{text!r}")
        return 0
    except Exception as exc:
        print(f"平台调用失败：{exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(selftest())