from __future__ import annotations

import base64
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Optional

from .config import host_matches, normalize_url_key

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_HOST_RE = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}", re.I)


@dataclass
class ResultItem:
    rank: int
    title: str
    href: str
    display: str
    real_url: str = ""
    snippet: str = ""
    links: list[str] = field(default_factory=list)
    kind: str = "organic"          # organic / ad / brand / card
    pos: int = 0                   # 页面结果顺序（含广告、卡片）
    extra_urls: list[str] = field(default_factory=list)
    hit_id: str = ""               # 截图标注用的 DOM 标识


def calc_global_rank(
    page: int,
    pos_in_page: int,
    per_page: int = 10,
    previous_organic: int | None = None,
) -> int:
    """自然结果全局位次。

    默认兼容旧口径：第 N 页第 M 位 = (N-1)*每页条数 + M。
    查询流程传入 previous_organic 时，按前面页实际自然结果数累计，
    以适配头条等一页实际条数可能少于 10 条的引擎。
    """
    if page < 1 or pos_in_page < 1 or per_page < 1:
        raise ValueError("page / pos_in_page / per_page 必须 >= 1")
    if previous_organic is not None:
        if previous_organic < 0:
            raise ValueError("previous_organic 必须 >= 0")
        return previous_organic + pos_in_page
    return (page - 1) * per_page + pos_in_page


KIND_LABEL = {
    "organic": "自然结果",
    "ad": "广告",
    "brand": "品牌专区",
    "card": "聚合卡片",
}


@dataclass
class PageResult:
    page: int
    url: str
    items: list[ResultItem] = field(default_factory=list)
    status: str = "ok"          # ok / no_results / captcha / network_error / error
    message: str = ""


def hostname_of(url: str) -> str:
    if not url:
        return ""
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except Exception:
        host = ""
    if host:
        return host.lower()
    m = _HOST_RE.search(url)
    return (m.group(0) if m else "").lower()


def decode_wrapped_url(url: str, engine: str) -> str:
    """把各引擎的跳转链接还原成真实 URL（不发起网络请求）。"""
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return url
    host = (parsed.hostname or "").lower()
    qs = urllib.parse.parse_qs(parsed.query)
    if engine == "google":
        if (parsed.path in ("/url", "/url/") or host in
                ("google.com", "www.google.com", "google.com.hk", "www.google.com.hk")):
            for key in ("q", "url"):
                if qs.get(key):
                    return qs[key][0]
    if engine == "bing" and "bing.com" in host and parsed.path.startswith("/ck/a"):
        u = (qs.get("u") or [""])[0]
        if u.startswith("a1"):
            u = u[2:]
            try:
                pad = "=" * (-len(u) % 4)
                return base64.urlsafe_b64decode(u + pad).decode("utf-8", "replace")
            except Exception:
                return url
    if engine == "toutiao" and "toutiao.com" in host:
        # 头条的跳转链接可能套 /search/jump?url=... 和 zlink.toutiao.com?...&h5_url=...，
        # 逐层拆到真实站点；手机的 zlink 包装不拆开会导致真实 URL 无法参与命中判定。
        current = url
        for _ in range(5):
            try:
                p = urllib.parse.urlparse(current)
                q = urllib.parse.parse_qs(p.query)
            except Exception:
                break
            ph = (p.hostname or "").lower()
            if "toutiao.com" not in ph:
                break
            nxt = ""
            if "/search/jump" in p.path:
                nxt = (q.get("url") or [""])[0]
            elif "zlink.toutiao.com" in ph:
                nxt = (q.get("h5_url") or q.get("url") or [""])[0]
            if not nxt or nxt == current:
                break
            if "://" not in nxt:
                try:
                    nxt = urllib.parse.unquote(nxt)
                except Exception:
                    pass
            if "://" not in nxt:
                break
            current = nxt
        return current
    return url


BAIDU_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return u || ''; } };
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };

  // 1) 品牌专区 / 顶部品牌广告：可见位置常把域名换成品牌名，真实 URL 藏在 data-mu
  const topAd = document.querySelector('#top-ad') || document.querySelector('[class*="columbus_banner"]');
  if (topAd) {
    const hitId = nextId();
    topAd.setAttribute('data-ic-hit', hitId);
    const anchors = Array.from(topAd.querySelectorAll('a'));
    const main = topAd.querySelector('a[data-mu]') || anchors[0];
    const mus = [];
    topAd.querySelectorAll('a[data-mu]').forEach((a) => {
      const v = a.getAttribute('data-mu');
      if (v) mus.push(v);
    });
    const titleNode = topAd.querySelector('[class*="banner_title-text"]');
    let title = titleNode ? clean(titleNode.textContent) : '';
    if (!title) title = clean((topAd.innerText || '').split('\n')[0] || '品牌专区');
    out.push({
      kind: 'brand',
      hit_id: hitId,
      title: title,
      href: main ? abs(main.getAttribute('href')) : '',
      mu: mus[0] || '',
      extra_mu: mus,
      display: '品牌专区',
      snippet: clean((topAd.innerText || '').slice(0, 200)),
      links: anchors.map((a) => abs(a.getAttribute('href'))).filter(Boolean).slice(0, 25),
    });
  }

  // 2) 左侧主结果列（自然结果 / 广告 / 富媒体卡片）
  const root = document.querySelector('#content_left');
  if (root) {
    Array.from(root.children).forEach((el) => {
      const h3 = el.querySelector('h3');
      const title = h3 ? clean(h3.textContent) : '';
      if (!title) return;
      const cls = String(el.className || '');
      const tpl = el.getAttribute('tpl') || '';
      if (tpl === 'recommend_list' || cls.includes('recommend')) return;
      let kind = 'organic';
      if (cls.includes('u2a6nht') || cls.includes('ec_') || el.querySelector('[data-placeid]')) kind = 'ad';
      else if (tpl && !tpl.startsWith('www')) kind = 'card';
      const a = h3.closest('a') || el.querySelector('a');
      const href = a ? abs(a.getAttribute('href')) : '';
      let mu = el.getAttribute('mu') || '';
      if (mu === 'null') mu = '';
      const extra_mu = [];
      el.querySelectorAll('a[data-mu], [data-landurl]').forEach((x) => {
        const v = x.getAttribute('data-mu') || x.getAttribute('data-landurl');
        if (v) extra_mu.push(v);
      });
      const showNode = el.querySelector('.c-showurl, .source-text, .siteLink_9TPPp, [class*="showurl"], [class*="source-text"]');
      let display = showNode ? clean(showNode.textContent) : '';
      if (!display) {
        const t = clean((el.innerText || '').slice(0, 120));
        const m = t.match(/(?:[a-z0-9-]+\.)+[a-z]{2,}/i);
        display = m ? m[0] : '';
      }
      if (display.length > 80) display = display.slice(0, 80);
      const hitId = nextId();
      el.setAttribute('data-ic-hit', hitId);
      out.push({
        kind, hit_id: hitId, title, href, mu, extra_mu, display, snippet: '',
        links: Array.from(el.querySelectorAll('a')).map((x) => abs(x.getAttribute('href'))).filter(Boolean).slice(0, 25),
      });
    });
  }
  return out;
}
"""

BING_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };
  const items = Array.from(document.querySelectorAll('#b_results > li.b_algo'));
  items.forEach((el) => {
    const a = el.querySelector('h2 a') || el.querySelector('.b_title a') || el.querySelector('a');
    const h3 = el.querySelector('h2');
    if (!a) return;
    const hitId = nextId();
    el.setAttribute('data-ic-hit', hitId);
    const title = clean(h3 ? h3.textContent : a.textContent);
    const citeNode = el.querySelector('cite') || el.querySelector('.b_attribution cite');
    const display = citeNode ? clean(citeNode.textContent) : '';
    const snippetNode = el.querySelector('.b_caption p, .b_snippet, p');
    const snippet = snippetNode ? clean(snippetNode.textContent).slice(0, 300) : '';
    const links = Array.from(el.querySelectorAll('a')).map(x => x.href).filter(Boolean).slice(0, 25);
    out.push({kind: 'organic', hit_id: hitId, title, href: a.href, mu: '', display, snippet, links});
  });
  // 竞价广告
  const ads = Array.from(document.querySelectorAll('#b_results > li.b_ad'));
  ads.forEach((el) => {
    const a = el.querySelector('h2 a') || el.querySelector('a');
    if (!a) return;
    const h2 = el.querySelector('h2');
    const title = clean(h2 ? h2.textContent : a.textContent);
    if (!title) return;
    const hitId = nextId();
    el.setAttribute('data-ic-hit', hitId);
    const citeNode = el.querySelector('cite') || el.querySelector('.b_attribution cite');
    const display = citeNode ? clean(citeNode.textContent) : '广告';
    const links = Array.from(el.querySelectorAll('a')).map(x => x.href).filter(Boolean).slice(0, 25);
    out.push({kind: 'ad', hit_id: hitId, title, href: a.href, mu: '', display, snippet: '', links});
  });
  return out;
}
"""

GOOGLE_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };
  const rso = document.querySelector('#rso') || document.querySelector('#search');
  if (!rso) return out;
  const cards = Array.from(rso.querySelectorAll('div')).filter((d) => {
    if (!d.querySelector('h3')) return false;
    const parent = d.parentElement;
    return parent && (parent.id === 'rso' || parent.closest('#rso'));
  });
  const tops = [];
  const h3s = Array.from(rso.querySelectorAll('h3'));
  h3s.forEach((h3) => {
    let card = h3.closest('#rso > div');
    if (!card) card = h3.closest('div.g');
    if (!card) {
      card = h3;
      for (let i = 0; i < 3 && card.parentElement; i++) card = card.parentElement;
    }
    if (tops.includes(card)) return;
    tops.push(card);
    const a = h3.closest('a') || card.querySelector('a');
    if (!a) return;
    const title = clean(h3.textContent);
    if (!title) return;
    const citeNode = card.querySelector('cite');
    const display = citeNode ? clean(citeNode.textContent) : '';
    const snippetNode = card.querySelector('.VwiC3b, .yXK7lf, span[class*="VwiC3b"]');
    const snippet = snippetNode ? clean(snippetNode.textContent).slice(0, 300) : '';
    const links = Array.from(card.querySelectorAll('a')).map(x => x.href).filter(Boolean).slice(0, 25);
    const hitId = nextId();
    card.setAttribute('data-ic-hit', hitId);
    out.push({kind: 'organic', hit_id: hitId, title, href: a.href, mu: '', display, snippet, links});
  });
  // 竞价广告：顶部/底部广告位
  ['#tads', '#tadsb', '#bottomads'].forEach((sel) => {
    const rootAd = document.querySelector(sel);
    if (!rootAd) return;
    Array.from(rootAd.querySelectorAll('h3')).forEach((h3) => {
      const a = h3.closest('a');
      if (!a) return;
      const title = clean(h3.textContent);
      if (!title) return;
      const card = h3.closest('div');
      const citeNode = card ? card.querySelector('cite') : null;
      const display = citeNode ? clean(citeNode.textContent) : '广告';
      const hitId = nextId();
      (card || h3).setAttribute('data-ic-hit', hitId);
      out.push({kind: 'ad', hit_id: hitId, title, href: a.href, mu: '', display, snippet: '', links: [a.href]});
    });
  });
  return out;
}
"""


TOUTIAO_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return u || ''; } };
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };

  // 头条页首的“头条热榜”也使用 cs-card-content，但没有 text-xl 标题，直接跳过。
  // “关键词-视频 / 小视频 / 用户 / 图片 / 直播 / 微头条 / 问答 / 话题 / 相关”等是聚合卡片，不能占用自然排名。
  const cards = Array.from(document.querySelectorAll('div.cs-card-content'));
  cards.forEach((el) => {
    const titleLink = el.querySelector('div.text-xl a');
    const headingNode = el.querySelector('div.text-xl');
    const heading = clean(headingNode ? (headingNode.innerText || headingNode.textContent) : '');
    if (!titleLink && !heading) return;

    const links = Array.from(el.querySelectorAll('a'))
      .map((x) => abs(x.getAttribute('href') || x.href))
      .filter(Boolean);
    const isSpecial = /-(视频|小视频|用户|图片|直播|微头条|问答|话题|相关)$/.test(heading) || heading === '相关搜索';

    if (isSpecial && heading && heading !== '相关搜索') {
      const hitId = nextId();
      el.setAttribute('data-ic-hit', hitId);
      out.push({
        kind: 'card', hit_id: hitId, title: heading,
        href: links[0] || '', mu: '', display: '', snippet: '', links: links
      });
      return;
    }
    if (!titleLink) return;

    const title = clean(titleLink.innerText || titleLink.textContent);
    if (!title) return;

    const href = abs(titleLink.getAttribute('href') || titleLink.href);
    const sourceNode = el.querySelector('.cs-source-content .text-ellipsis');
    const snippetNode = el.querySelector('.text-default');
    const display = clean(sourceNode ? (sourceNode.innerText || sourceNode.textContent) : '');
    const snippet = clean(snippetNode ? (snippetNode.innerText || snippetNode.textContent) : '');

    const hitId = nextId();
    el.setAttribute('data-ic-hit', hitId);
    out.push({
      kind: 'organic', hit_id: hitId, title: title, href: href,
      mu: '', display: display, snippet: snippet, links: links
    });
  });
  return out;
}
"""



BAIDU_MOBILE_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return u || ''; } };
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };
  const parseJson = (raw) => { try { return JSON.parse(raw || ''); } catch (e) { return null; } };
  const decodeMaybe = (u) => {
    let v = String(u || '');
    for (let i = 0; i < 2; i++) {
      if (!v.includes('%')) break;
      try { v = decodeURIComponent(v); } catch (e) { break; }
    }
    return v;
  };
  const pickUrl = (el) => {
    if (!el || !el.getAttribute) return '';
    for (const name of ['rl-link-data-url', 'data-url', 'data-landurl']) {
      const v = el.getAttribute(name);
      if (v && /^https?:\/\//i.test(v)) return v;
    }
    const ivk = parseJson(el.getAttribute('rl-link-data-ivk'));
    if (ivk) {
      const u = (ivk.control && ivk.control.dataUrl) || ivk.dataUrl || '';
      if (u && /^https?:\/\//i.test(u)) return u;
    }
    const ci = parseJson(el.getAttribute('data-click-info'));
    if (ci) {
      let ex = ci.extra;
      if (typeof ex === 'string') ex = parseJson(ex);
      let u = ex && (ex.url || ex.murl || ex.target_url);
      if (u) {
        u = decodeMaybe(u);
        if (/^https?:\/\//i.test(u)) return u;
      }
    }
    return '';
  };
  const articles = Array.from(document.querySelectorAll('article'));
  articles.forEach((el) => {
    if (el.parentElement && el.parentElement.closest('article')) return;
    const h3 = el.querySelector('h3');
    if (!h3) return;
    const cls = String(el.className || '');
    if (/cosc-card-zk|c-zk-container|card-custom|main-hotbrand|head-hide|rich-media-top|ai-answer|card_zk/i.test(cls)) return;
    const text = clean(el.innerText || el.textContent || '');
    if (!text || text.length < 8) return;
    if (/^(大家还在搜|相关搜索|热门搜索|百度热搜|品牌热搜)/.test(text)) return;
    const titleNode = h3.querySelector('.tts-b-hl') || h3;
    let title = '';
    if (titleNode) {
      const clone = titleNode.cloneNode(true);
      clone.querySelectorAll('.cos-tag, .cos-icon, .c-icon, [class*="tag"]').forEach((n) => n.remove());
      title = clean(clone.textContent || '');
    }
    if (!title) title = clean(h3.textContent || '');
    if (!title) return;
    let real = pickUrl(el);
    if (!real) {
      const nodes = Array.from(el.querySelectorAll('[rl-link-data-url], [rl-link-data-ivk], [data-click-info], [data-url]')).slice(0, 8);
      for (const node of nodes) { real = pickUrl(node); if (real) break; }
    }
    const links = Array.from(el.querySelectorAll('a')).map((a) => abs(a.getAttribute('href') || a.href)).filter(Boolean);
    if (!real) {
      const direct = links.find((u) => !/baidu\.com\/(from=|link|s\?)/i.test(u) && !/wappass\.baidu\.com/i.test(u));
      if (direct) real = direct;
    }
    if (!real) return;
    const sourceNode = el.querySelector('.cosc-source, .c-showurl, [class*="source-text"], [class*="source-content"]');
    let display = sourceNode ? clean(sourceNode.innerText || sourceNode.textContent || '') : '';
    let host = '';
    try { host = new URL(real).hostname.replace(/^www\./i, ''); } catch (e) {}
    if (host) {
      if (!display) display = host;
      else if (!display.toLowerCase().includes(host.toLowerCase())) display = host + ' · ' + display;
    } else if (!display) {
      display = real;
    }
    const hitId = nextId();
    el.setAttribute('data-ic-hit', hitId);
    const knownAd = /推广|广告|商业广告/.test(String(text.slice(0, 40) + ' ' + cls));
    // 手机百度把视频、股票/小程序等垂直卡片也做成带 h3 的 article，不能混进自然排名。
    const knownCard = /^https?:\/\/(?:[^/]+\.)?smartapps\.baidu\.com(?:\/|$)/i.test(real)
      || real.toLowerCase().includes('baidu.com/video/page')
      || /^https?:\/\/[^/]*baidu\.com\/sf\//i.test(real);
    out.push({
      kind: knownAd ? 'ad' : (knownCard ? 'card' : 'organic'),
      hit_id: hitId, title: title.slice(0, 180), href: real,
      mu: real, display: display.slice(0, 100),
      snippet: text.slice(0, 260), links: links.slice(0, 20),
    });
  });
  return out;
}
"""

GOOGLE_MOBILE_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  let seq = 0;
  const nextId = () => { seq += 1; return 'ic-' + seq; };
  const seenCards = new Set();
  const anchors = Array.from(document.querySelectorAll('#rso a.UBFage, #search a.UBFage'));
  anchors.forEach((a) => {
    const href = a.href || '';
    if (!href || !/^https?:/i.test(href)) return;
    const card = a.closest('div.MjjYud, div.g') || a;
    if (seenCards.has(card)) return;
    seenCards.add(card);
    const heading = a.querySelector('[role="heading"], h2, h3');
    let title = clean(heading ? (heading.innerText || heading.textContent) : '');
    if (!title) {
      const lines = (a.innerText || '').split(/\n+/).map(clean).filter(Boolean);
      title = lines[1] || lines[0] || '';
    }
    if (!title) return;
    const fullText = clean(a.innerText || a.textContent || '');
    let display = '';
    const headIdx = fullText.indexOf(title);
    if (headIdx > 0) display = fullText.slice(0, headIdx).trim();
    if (!display) {
      const citeNode = a.querySelector('cite, [class*="cite"], [class*="url"], .GkAmnd, .nC62wb');
      display = clean(citeNode ? (citeNode.innerText || citeNode.textContent) : '');
    }
    if (display.length > 120) display = display.slice(0, 120);
    let snippet = fullText;
    if (headIdx >= 0) snippet = fullText.slice(headIdx + title.length).trim();
    const cardText = clean(card.innerText || card.textContent || '');
    const isAd = /(^|\s)(赞助|广告|Sponsored)(\s|$)/.test(cardText.slice(0, 80))
      || !!card.querySelector('[data-text-ad]');
    const hitId = nextId();
    card.setAttribute('data-ic-hit', hitId);
    out.push({
      kind: isAd ? 'ad' : 'organic',
      hit_id: hitId, title: title.slice(0, 180), href: href,
      mu: '', display: display.slice(0, 120), snippet: snippet.slice(0, 300), links: [href],
    });
  });
  return out;
}
"""

TOUTIAO_MOBILE_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return u || ''; } };
  const decodeMaybe = (s) => {
    let v = String(s || '');
    for (let i = 0; i < 2; i++) {
      if (!v.includes('%')) break;
      try { v = decodeURIComponent(v); } catch (e) { break; }
    }
    return v;
  };
  const unwrap = (u) => {
    let cur = abs(u);
    for (let i = 0; i < 5; i++) {
      let p;
      try { p = new URL(cur); } catch (e) { break; }
      const host = (p.hostname || '').toLowerCase();
      if (!host.includes('toutiao.com')) break;
      let nxt = '';
      if (p.pathname.includes('/search/jump')) {
        nxt = p.searchParams.get('url') || '';
      } else if (host.includes('zlink.toutiao.com')) {
        nxt = p.searchParams.get('h5_url') || p.searchParams.get('url') || '';
      }
      if (!nxt) break;
      nxt = decodeMaybe(nxt);
      if (!/^https?:\/\//i.test(nxt) || nxt === cur) break;
      cur = nxt;
    }
    return cur;
  };
  const hostOf = (u) => {
    try { return new URL(u).hostname.replace(/^www\./i, '').toLowerCase(); } catch (e) { return ''; }
  };
  const out = [];
  let seq = 0;
  const cards = Array.from(document.querySelectorAll('.result-content'));
  cards.forEach((container) => {
    const card = container.querySelector('[class*="natural-card"]')
      || (String(container.className || '').includes('natural-card') ? container : null);
    if (!card) return;
    const direct = card.closest('.result-content') ? card : container;
    const titleNode = direct.querySelector('a.l-card-title, a.l-header, [class*="l-card-title"], h3 a, h3');
    let title = clean(titleNode ? (titleNode.innerText || titleNode.textContent || '') : '');
    if (!title) {
      const lines = (direct.innerText || '').split(/\n+/).map(clean).filter(Boolean);
      title = lines[0] || '';
    }
    if (!title) return;
    const linkNode = (titleNode && titleNode.closest('a[href]'))
      || direct.querySelector('a.l-card-title[href], a.l-header[href], a[href*="/search/jump"]')
      || direct.querySelector('a[href]');
    if (!linkNode) return;
    const rawHref = abs(linkNode.getAttribute('href') || linkNode.href || '');
    if (!/^https?:/i.test(rawHref)) return;
    const real = unwrap(rawHref);
    const sourceNode = direct.querySelector('.l-source, [class*="l-source"]');
    const source = clean(sourceNode ? (sourceNode.innerText || sourceNode.textContent || '') : '');
    const host = hostOf(real);
    let display = host;
    if (source) {
      display = host && !source.toLowerCase().includes(host) ? (source + ' · ' + host) : source;
    }
    const paraNode = direct.querySelector('.l-paragraph, [class*="l-paragraph"]');
    let snippet = clean(paraNode ? (paraNode.innerText || paraNode.textContent || '') : '');
    if (!snippet) snippet = clean(direct.innerText || direct.textContent || '');
    const links = Array.from(direct.querySelectorAll('a[href]'))
      .map((a) => abs(a.getAttribute('href') || a.href || '')).filter(Boolean).slice(0, 20);
    if (rawHref && !links.includes(rawHref)) links.unshift(rawHref);
    if (real && !links.includes(real)) links.unshift(real);
    const fullText = clean(direct.innerText || direct.textContent || '');
    const cls = String(direct.className || '');
    const isAd = /(^|\s)(广告|商业推广|赞助)(\s|$)/.test(fullText.slice(0, 60))
      || /(^|[\s_-])ad([\s_-]|$)/i.test(cls);
    const hitId = 'ic-' + (++seq);
    direct.setAttribute('data-ic-hit', hitId);
    out.push({
      kind: isAd ? 'ad' : 'organic',
      hit_id: hitId, title: title.slice(0, 180), href: real || rawHref,
      mu: real || '', display: display.slice(0, 120),
      snippet: snippet.slice(0, 280), links: links,
    });
  });
  return out;
}
"""


RELATED_LABELS = ("相关搜索", "大家还在搜", "相關搜尋", "Related searches",
                  "用户还搜索了", "用戶還搜尋了", "用户还在搜", "用戶還在搜")

SUGGEST_JS = r"""
(args) => {
  const sels = args.sels || [];
  const itemSels = args.itemSels || [];
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 20 && r.height > 10 && cs.display !== 'none'
      && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  let panel = null;
  for (const sel of sels) {
    let nodes = [];
    try { nodes = Array.from(document.querySelectorAll(sel)); } catch (e) { continue; }
    for (const el of nodes) {
      if (!vis(el)) continue;
      const text = clean(el.textContent || '');
      if (text.length < 2) continue;
      panel = el;
      break;
    }
    if (panel) break;
  }
  if (!panel) return null;
  let items = [];
  for (const sel of itemSels) {
    try { items = Array.from(panel.querySelectorAll(sel)); } catch (e) { items = []; }
    if (items.length >= 2) break;
  }
  if (items.length < 2) items = Array.from(panel.querySelectorAll('li,[role="option"]'));
  if (items.length < 2) items = Array.from(panel.children);
  const words = [];
  for (const el of items) {
    let t = clean(el.textContent || '');
    t = t.replace(/\s+/g, '');
    if (!t || t.length > 60) continue;
    if (!words.includes(t)) words.push(t);
  }
  if (!words.length) return null;
  const r = panel.getBoundingClientRect();
  return {
    words: words.slice(0, 15),
    rect: {x: r.left + (window.scrollX || 0), y: r.top + (window.scrollY || 0),
           w: r.width, h: r.height},
  };
}
"""

RELATED_JS = r"""
(labels) => {
  const set = new Set(labels || []);
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 40 && r.height > 12 && cs.display !== 'none'
      && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  document.querySelectorAll('[data-ic-related]').forEach((el) => el.removeAttribute('data-ic-related'));
  const nodes = Array.from(document.querySelectorAll('h2,h3,h4,div,span,strong,p'));
  let pick = null, pickRect = null, pickArea = 0, pickLinks = 0;
  for (const node of nodes) {
    if (!vis(node)) continue;
    const raw = clean(node.innerText || node.textContent || '');
    if (!raw) continue;
    const label = raw.replace(/[：:]\s*$/, '');
    if (!set.has(label)) continue;
    let box = node;
    let candidate = null;
    for (let i = 0; i < 4; i++) {
      const parent = box.parentElement;
      if (!parent || parent === document.body) break;
      const r = parent.getBoundingClientRect();
      const textLen = clean(parent.innerText || '').length;
      if (r.width < 200 || r.height > 800
          || r.width > window.innerWidth * 1.02 || textLen > 2000) break;
      box = parent;
      if (r.height < 60) continue;
      if (box.querySelectorAll('a').length >= 3 && r.height >= 80) { candidate = box; break; }
    }
    if (!candidate) continue;
    const r = candidate.getBoundingClientRect();
    const area = r.width * r.height;
    if (area <= pickArea) continue;
    pick = candidate;
    pickRect = r;
    pickArea = area;
    pickLinks = candidate.querySelectorAll('a').length;
  }
  if (!pick || !pickRect) return null;
  pick.setAttribute('data-ic-related', '1');
  return {x: pickRect.left + (window.scrollX || 0), y: pickRect.top + (window.scrollY || 0),
          w: pickRect.width, h: pickRect.height, links: pickLinks};
}
"""


class BaseEngine:
    name = ""
    label = ""
    wait_selector = ""
    page_size = 10
    home_url = ""                 # 引擎首页，拟人搜索从这里进
    search_inputs: tuple[str, ...] = ()   # 首页搜索框候选选择器
    suggest_selectors: tuple[str, ...] = ()   # 搜索联想下拉面板
    suggest_items: tuple[str, ...] = ()       # 下拉词条目
    human_typing = True           # 首页搜索框能否直接输入（头条首页会跳到资讯站，改为直接开结果页）
    search_url_tokens: tuple[str, ...] = ()   # 结果页 URL 特征，用来确认“确实进了结果页”
    # 零结果页没有结果容器，等选择器会白等满超时；这些文案出现即视为页面已经出结果
    empty_markers: tuple[str, ...] = ()
    # 移动端模式（视口/UA/触控由 BrowserSession 模拟）专用配置
    mobile_wait_selector = ""
    mobile_home_url = ""
    mobile_search_inputs: tuple[str, ...] = ()
    mobile_suggest_selectors: tuple[str, ...] = ()
    mobile_suggest_items: tuple[str, ...] = ()
    mobile_search_url_tokens: tuple[str, ...] = ()
    mobile_empty_markers: tuple[str, ...] = ()
    mobile_build_url: bool = False   # 为 True 时移动端 URL 单独构造
    mobile_paginate_click: bool = False  # 为 True 时移动端翻页要使用页面生成的下页链接
    captcha_selectors: tuple[str, ...] = ()   # 可见时视为安全验证/验证码拦截

    def build_url(self, keyword: str, page: int, per_page: int = 10,
                  mobile: bool = False) -> str:
        raise NotImplementedError

    def extract_js(self, mobile: bool = False) -> str:
        raise NotImplementedError

    def wait_selector_for(self, mobile: bool = False) -> str:
        return (self.mobile_wait_selector or self.wait_selector) if mobile else self.wait_selector

    def home_url_for(self, mobile: bool = False) -> str:
        return (self.mobile_home_url or self.home_url) if mobile else self.home_url

    def search_inputs_for(self, mobile: bool = False) -> tuple[str, ...]:
        return (self.mobile_search_inputs or self.search_inputs) if mobile else self.search_inputs

    def suggest_selectors_for(self, mobile: bool = False) -> tuple[str, ...]:
        return (self.mobile_suggest_selectors or self.suggest_selectors) if mobile else self.suggest_selectors

    def suggest_items_for(self, mobile: bool = False) -> tuple[str, ...]:
        return (self.mobile_suggest_items or self.suggest_items) if mobile else self.suggest_items

    def search_url_tokens_for(self, mobile: bool = False) -> tuple[str, ...]:
        return (self.mobile_search_url_tokens or self.search_url_tokens) if mobile else self.search_url_tokens

    def empty_markers_for(self, mobile: bool = False) -> tuple[str, ...]:
        return (self.mobile_empty_markers or self.empty_markers) if mobile else self.empty_markers

    def blocked_reason(self, url: str, body_text: str) -> str:
        return ""

    def parse_items(self, raw: list[dict[str, Any]]) -> list[ResultItem]:
        items: list[ResultItem] = []
        organic = 0
        seen: set[tuple[str, str]] = set()
        for row in raw:
            href = (row.get("href") or "").strip()
            title = (row.get("title") or "").strip()
            kind = (row.get("kind") or "organic").strip() or "organic"
            key = (kind, title, href)
            if not title or key in seen:
                continue
            seen.add(key)

            extra = [str(x).strip() for x in (row.get("extra_mu") or []) if x and str(x).strip() != "null"]
            mu = str(row.get("mu") or "").strip()
            if mu == "null":
                mu = ""

            if kind == "organic":
                organic += 1

            items.append(
                ResultItem(
                    rank=organic if kind == "organic" else 0,
                    pos=len(items) + 1,
                    title=title,
                    href=href,
                    display=(row.get("display") or "").strip()[:120],
                    snippet=(row.get("snippet") or "").strip(),
                    real_url=mu or (extra[0] if extra else ""),
                    links=[str(x) for x in (row.get("links") or []) if x],
                    kind=kind,
                    extra_urls=extra,
                    hit_id=str(row.get("hit_id") or ""),
                )
            )
        return items


class BaiduEngine(BaseEngine):
    name = "baidu"
    label = "百度"
    wait_selector = "#content_left"
    home_url = "https://www.baidu.com/"
    search_inputs = ("#chat-textarea", "#kw")   # 新版首页是 AI 搜索框，回车仍会进经典结果页
    suggest_selectors = (".ai-bdsug", ".bdsug")
    suggest_items = (".bdsug-item",)
    search_url_tokens = ("/s?",)
    empty_markers = ("未找到相关结果", "抱歉，未找到", "很抱歉，没有找到")
    mobile_wait_selector = "article.cosc-card, article.c-container, #content_left"
    mobile_paginate_click = True
    mobile_search_inputs = ("#kw", "input[name=\"wd\"]", "input[type=\"search\"]", "#chat-textarea")
    mobile_suggest_selectors = (".suggest-div", ".suggest-panel", ".suggest-content")
    mobile_suggest_items = (".sug", ".sug button")
    mobile_empty_markers = ("未找到相关结果", "抱歉，未找到", "很抱歉，没有找到",
                            "没有找到相关", "未找到与", "暂无相关结果")
    captcha_selectors = (".bcap-slider, #bcap-wrapper, iframe[src*=\"captcha\"]",)

    def build_url(self, keyword: str, page: int, per_page: int = 10,
                  mobile: bool = False) -> str:
        q = urllib.parse.quote(keyword)
        pn = (page - 1) * per_page
        return f"https://www.baidu.com/s?wd={q}&ie=utf-8&rn={per_page}&pn={pn}"

    def extract_js(self, mobile: bool = False) -> str:
        return BAIDU_MOBILE_JS if mobile else BAIDU_JS

    def blocked_reason(self, url: str, body_text: str) -> str:
        low = (url or "").lower()
        if "wappass.baidu.com" in low or "/static/captcha" in low:
            return "百度安全验证（验证码），请降低频率或在可见模式下人工验证"
        if "安全验证" in body_text and "百度" in body_text and len(body_text) < 600:
            return "百度安全验证（验证码）"
        return ""


class BingEngine(BaseEngine):
    name = "bing"
    label = "必应"
    wait_selector = "#b_results"
    home_url = "https://cn.bing.com/"
    search_inputs = ("#sb_form_q", "input[name=\"q\"]")
    suggest_selectors = ("#sa_ul", "#sw_as", ".sa_as")
    suggest_items = ("#sa_ul li", "li")
    search_url_tokens = ("/search?",)
    mobile_search_inputs = ("#sb_form_q", "input[name=\"q\"]")
    mobile_build_url = True
    mobile_empty_markers = ("未找到相关结果", "没有与此相关的结果",
                            "找不到与以下搜索词相关的结果", "没有找到与此相关的结果")

    def build_url(self, keyword: str, page: int, per_page: int = 10,
                  mobile: bool = False) -> str:
        q = urllib.parse.quote(keyword)
        first = (page - 1) * per_page + 1
        if mobile:
            # 移动端不要带 count/setlang，完整参数偶发返回错乱结果；first 负责翻页。
            return f"https://cn.bing.com/search?q={q}&first={first}&mkt=zh-CN"
        return f"https://cn.bing.com/search?q={q}&first={first}&count={per_page}&mkt=zh-CN&setlang=zh-Hans"

    def extract_js(self, mobile: bool = False) -> str:
        return BING_JS

    def blocked_reason(self, url: str, body_text: str) -> str:
        low = (url or "").lower()
        if "captcha" in low or "challenge" in low:
            return "必应人机验证，请降低频率或在可见模式下人工验证"
        if "Verify you are human" in body_text or "请验证你是人类" in body_text:
            return "必应人机验证"
        return ""


class GoogleEngine(BaseEngine):
    name = "google"
    label = "谷歌"
    wait_selector = "#search, #rso"
    home_url = "https://www.google.com/"
    search_inputs = ("textarea[name=\"q\"]", "input[name=\"q\"]")
    suggest_selectors = ("ul[role=\"listbox\"]",)
    suggest_items = ("[role=\"option\"]",)
    search_url_tokens = ("/search?",)
    mobile_search_inputs = ("textarea[name=\"q\"]", "input[name=\"q\"]")
    mobile_empty_markers = ("没有找到与", "找不到和您查询的", "未能找到与", "No results found")

    def build_url(self, keyword: str, page: int, per_page: int = 10,
                  mobile: bool = False) -> str:
        q = urllib.parse.quote(keyword)
        start = (page - 1) * per_page
        return f"https://www.google.com/search?q={q}&start={start}&num={per_page}&hl=zh-CN"

    def extract_js(self, mobile: bool = False) -> str:
        return GOOGLE_MOBILE_JS if mobile else GOOGLE_JS

    def blocked_reason(self, url: str, body_text: str) -> str:
        low = (url or "").lower()
        if "consent.google" in low:
            return "谷歌 Cookie 同意页，请检查网络/区域设置"
        if "sorry/index" in low:
            return "谷歌触发异常流量验证（需代理质量较好或人工验证）"
        if "unusual traffic" in body_text.lower() or "detected unusual traffic" in body_text.lower():
            return "谷歌触发异常流量验证"
        return ""


class ToutiaoEngine(BaseEngine):
    name = "toutiao"
    label = "头条搜索"
    wait_selector = "div.text-xl"
    home_url = "https://so.toutiao.com/"
    search_inputs = ("input[placeholder*=\"搜索\"]", "input[type=\"search\"]", "input.search-input")
    suggest_selectors = ("div[class*=\"sug_\"]",)
    suggest_items = ("div[class*=\"item_\"] span", "span[class*=\"text-underline-hover\"]")
    search_url_tokens = ("/search?",)
    human_typing = False   # so.toutiao.com 会跳到 www.toutiao.com 资讯首页，搜索框不落到搜索结果
    mobile_wait_selector = ".result-content"
    mobile_home_url = "https://m.toutiao.com/"
    mobile_search_inputs = ("input[name=\"keyword\"]", "input[type=\"search\"]",
                            "input[placeholder*=\"搜索\"]")
    mobile_suggest_selectors = ('div[class*="middle-panel_"]', 'div[class*="container_"]')
    mobile_suggest_items = ('[class*="associate-item_"]',)
    mobile_empty_markers = ("未找到相关结果", "没有找到相关结果", "暂无相关结果",
                            "抱歉，未找到", "没有找到与")
    mobile_build_url = True
    mobile_paginate_click = True
    captcha_selectors = ("iframe[src*=\"verifycenter/captcha\"], iframe[src*=\"captcha\"]",)

    def build_url(self, keyword: str, page: int, per_page: int = 10,
                  mobile: bool = False) -> str:
        q = urllib.parse.quote(keyword)
        if mobile:
            # 手机版头条用 wap 版搜索页；首次可能触发滑块验证，走既有手动验证流程。
            base = f"https://so.toutiao.com/search?keyword={q}&dvpf=wap"
            if page <= 1:
                return base
            # 手机版翻页依赖页面生成链接（带 search_id），navigate_search 会点击分页入口；
            # 这里的参数只作日志/兜底展示。
            off = (page - 1) * per_page
            return f"{base}&offset={off}&start_index={off}"
        if page <= 1:
            return f"https://so.toutiao.com/search?keyword={q}&dvpf=pc"
        # 头条翻页依赖首屏生成的 search_id，不能只靠参数直连；
        # checker 会用“下一页”链接翻页。这里的 URL 仅作日志/兜底展示。
        return (f"https://so.toutiao.com/search?keyword={q}&dvpf=pc"
                f"&pd=synthesis&source=pagination&action_type=pagination"
                f"&page_num={page - 1}")

    def extract_js(self, mobile: bool = False) -> str:
        return TOUTIAO_MOBILE_JS if mobile else TOUTIAO_JS

    def blocked_reason(self, url: str, body_text: str) -> str:
        low = (url or "").lower()
        if "captcha" in low or "wappass" in low or "/verify" in low:
            return "头条搜索触发安全验证，请降低频率或在可见模式下人工验证"
        if "安全验证" in body_text and "头条" in body_text:
            return "头条搜索触发安全验证"
        return ""


ENGINES: dict[str, BaseEngine] = {
    "baidu": BaiduEngine(),
    "bing": BingEngine(),
    "google": GoogleEngine(),
    "toutiao": ToutiaoEngine(),
}


def get_engine(name: str) -> BaseEngine:
    return ENGINES[name]


def judge_hit(item: ResultItem, target: str, engine: str,
              exact_url: str = "") -> tuple[bool, str]:
    """判定结果项是否命中目标。

    exact_url 非空表示「锁定具体链接」：host + 路径必须与目标页一致才算命中，
    不再把同域名的其它页面算进来；为空时沿用整域匹配（真实 URL 优先，可见域名兜底）。
    """
    urls = []
    if item.real_url:
        urls.append(item.real_url)
    urls.extend(item.extra_urls)
    if item.href:
        urls.append(decode_wrapped_url(item.href, engine))
    urls.extend(decode_wrapped_url(u, engine) for u in item.links)

    if exact_url:
        for u in urls:
            if normalize_url_key(u) == exact_url:
                return True, u
        return False, ""

    for u in urls:
        h = hostname_of(u)
        if h and host_matches(h, target):
            return True, u

    # 可见域名位置（百度品牌词会被换成品牌名，此处只做兜底）
    display = (item.display or "").lower()
    if target in display:
        # Google 的 /goto?url= 有时是加密参数，无法还原真实地址；
        # 此时优先用结果卡片的可见域名，避免报告里写成一串跳转链接。
        visible = (item.display or "").strip()
        if visible:
            if "://" in visible:
                return True, visible
            match = _HOST_RE.search(visible)
            if match:
                return True, "https://" + match.group(0)
        return True, item.real_url or item.href
    return False, ""
