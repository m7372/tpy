#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عائلتنا TV — مستخرج روابط البث  /  Aeltna TV stream extractor
================================================================
- pure stdlib  (يشتغل على Pydroid من غير pip)
- يسحب الشجرة كاملة (أقسام -> أقسام فرعية -> عناصر)
- يفك تشفير ردود الـ API (AES-256-CBC مكتوب بايثون خالص)
- يفك صيغ المصدر: 413<F>URL  ·  urlvplayer://  ·  A!B!C  ·  URL<<R>>REFERER  ·  URL|user-agent=..&referer=..
- يفحص كل رابط فحص حقيقي (مانيفست + أول سيجمنت) ويطلّع الشغال بس
- يحقن الهيدرز (UA / Referer / Origin) بأربع استراتيجيات لحد ما يواحد يشتغل
- تحديث تلقائي (--watch) · سيرفر محلي بيحقن الهيدرز (--serve) · استكمال (--resume)

الاستخدام السريع:
    python aeltna.py                 # سحب + فحص + إخراج الشغال بس
    python aeltna.py --no-check      # سحب سريع من غير فحص
    python aeltna.py --limit 3000    # فحص أول 3000 رابط
    python aeltna.py --threads 48    # سرعة الفحص
    python aeltna.py --serve         # سيرفر محلي على 8088 يحقن الهيدرز
    python aeltna.py --watch 20      # تحديث تلقائي كل 20 دقيقة
    python aeltna.py --diag          # تشخيص: الاتصال + الهوست + التشفير
"""

import os
import re
import sys
import json
import time
import gzip
import zlib
import base64
import socket
import ssl
import threading
import argparse
import urllib.request
import urllib.parse
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

VERSION = "1.0"

# ─────────────────────────────────────────────────────────────────────────────
#  إعدادات التطبيق (مستخرجة من الحزمة)
# ─────────────────────────────────────────────────────────────────────────────
HOST        = "https://4if16snmumghp0i4cj4f82c2uhsxh55ptay3rsk03zl9vznzwg.sa050.shop"
API_PREFIX  = "/api/v6.2/"
HEADER_ID   = "c0fc0d759097ebae"
APP_UA      = "Mozilla/5.0 (Android 15; Mobile; rv:145.0) Gecko/145.0 Firefox/145.0"
AES_KEY_HEX = "4E5C6D1A8B3FE8137A3B9DF26A9C4DE195267B8E6F6C0B4E1C3AE1D27F2B4E6F"
AES_IV_HEX  = "A9C21F8D7E6B4A9DB12E4F9D5C1A7B8E"

BROWSER_UA  = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36")
EXO_UA      = "ExoPlayerLib/2.19.1 (Linux; Android 14) AndroidXMedia3/1.4.1"
FF_UA       = "Mozilla/5.0 (Android 15; Mobile; rv:145.0) Gecko/145.0 Firefox/145.0"

OUT_PREFIX  = "aeltna"
STATE_FILE  = "aeltna_state.json"
RAW_FILE    = "aeltna_channels.json"

_print_lock = threading.Lock()


def log(*a):
    with _print_lock:
        print(*a)
        sys.stdout.flush()


# ─────────────────────────────────────────────────────────────────────────────
#  AES-256-CBC  (pure python — decrypt only)
# ─────────────────────────────────────────────────────────────────────────────
_SBOX = [
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36, 0x6c, 0xd8, 0xab, 0x4d]


def _xtime(a):
    a <<= 1
    if a & 0x100:
        a ^= 0x11b
    return a & 0xff


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


_T9 = [_mul(x, 9) for x in range(256)]
_T11 = [_mul(x, 11) for x in range(256)]
_T13 = [_mul(x, 13) for x in range(256)]
_T14 = [_mul(x, 14) for x in range(256)]


class AES(object):
    def __init__(self, key):
        if len(key) not in (16, 24, 32):
            raise ValueError("bad key length")
        self.nk = len(key) // 4
        self.nr = self.nk + 6
        self._expand(key)

    def _expand(self, key):
        nk, nr = self.nk, self.nr
        w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
        for i in range(nk, 4 * (nr + 1)):
            temp = list(w[i - 1])
            if i % nk == 0:
                temp = temp[1:] + temp[:1]
                temp = [_SBOX[b] for b in temp]
                temp[0] ^= _RCON[i // nk - 1]
            elif nk > 6 and i % nk == 4:
                temp = [_SBOX[b] for b in temp]
            w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
        self.rk = w

    def _ark(self, s, rnd):
        for c in range(4):
            k = self.rk[rnd * 4 + c]
            for r in range(4):
                s[r][c] ^= k[r]

    def _isr(self, s):
        for r in range(1, 4):
            s[r] = s[r][-r:] + s[r][:-r]

    def _isb(self, s):
        for r in range(4):
            row = s[r]
            for c in range(4):
                row[c] = _INV_SBOX[row[c]]

    def _imc(self, s):
        for c in range(4):
            a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
            s[0][c] = _T14[a0] ^ _T11[a1] ^ _T13[a2] ^ _T9[a3]
            s[1][c] = _T9[a0] ^ _T14[a1] ^ _T11[a2] ^ _T13[a3]
            s[2][c] = _T13[a0] ^ _T9[a1] ^ _T14[a2] ^ _T11[a3]
            s[3][c] = _T11[a0] ^ _T13[a1] ^ _T9[a2] ^ _T14[a3]

    def decrypt_block(self, b):
        s = [[b[0], b[4], b[8], b[12]],
             [b[1], b[5], b[9], b[13]],
             [b[2], b[6], b[10], b[14]],
             [b[3], b[7], b[11], b[15]]]
        self._ark(s, self.nr)
        for rnd in range(self.nr - 1, 0, -1):
            self._isr(s); self._isb(s); self._ark(s, rnd); self._imc(s)
        self._isr(s); self._isb(s); self._ark(s, 0)
        return bytes(s[r][c] for c in range(4) for r in range(4))

    def decrypt_cbc(self, data, iv):
        n = len(data) - (len(data) % 16)
        data = data[:n]
        out = bytearray()
        prev = bytes(iv)
        db = self.decrypt_block
        for i in range(0, n, 16):
            blk = data[i:i + 16]
            dec = db(blk)
            out += bytes(x ^ y for x, y in zip(dec, prev))
            prev = blk
        if out:
            pad = out[-1]
            if 1 <= pad <= 16 and out[-pad:] == bytes([pad]) * pad:
                out = out[:-pad]
        return bytes(out)


_AES = None
_AES_LOCK = threading.Lock()


def aes_decrypt(raw):
    global _AES
    with _AES_LOCK:
        if _AES is None:
            _AES = AES(bytes.fromhex(AES_KEY_HEX))
    return _AES.decrypt_cbc(raw, bytes.fromhex(AES_IV_HEX))


# ─────────────────────────────────────────────────────────────────────────────
#  HTTP  +  API
# ─────────────────────────────────────────────────────────────────────────────
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

BASE_HEADERS = {
    "id": HEADER_ID,
    "user-agent": APP_UA,
    "accept-encoding": "gzip",
    "accept": "*/*",
}

OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=SSL_CTX))


def http_get(url, headers=None, timeout=15, max_bytes=300000, proxy=None):
    """يرجّع (status, headers_dict, body_bytes)."""
    h = dict(BASE_HEADERS)
    if headers:
        for k, v in headers.items():
            if v:
                h[k] = v
    h.setdefault("user-agent", APP_UA)
    req = urllib.request.Request(url, headers=h)
    opener = OPENER
    use_proxy = proxy if proxy is not None else os.environ.get("AELTNA_PROXY", "")
    if use_proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": use_proxy, "https": use_proxy}),
            urllib.request.HTTPSHandler(context=SSL_CTX))
    r = opener.open(req, timeout=timeout)
    body = r.read(max_bytes)
    if body[:2] == b"\x1f\x8b":
        try:
            body = gzip.decompress(body)
        except Exception:
            pass
    return r.status, dict(r.headers), body


def _b64_fix(s):
    s = s.strip()
    for a, b in (("\r", ""), ("\n", ""), (" ", ""), ("\t", ""), ("-", "+"), ("_", "/")):
        s = s.replace(a, b)
    if len(s) % 4:
        s += "=" * (4 - len(s) % 4)
    return s


def api_get(path, timeout=20, retries=3):
    last = None
    for att in range(retries):
        try:
            st, hd, body = http_get(HOST + path, timeout=timeout)
            if st != 200:
                raise RuntimeError("HTTP %s" % st)
            raw = base64.b64decode(_b64_fix(body.decode("utf-8", "replace")))
            text = aes_decrypt(raw).decode("utf-8", "replace")
            return json.loads(text)
        except Exception as e:
            last = e
            time.sleep(0.5 * (att + 1))
    raise last


# ─────────────────────────────────────────────────────────────────────────────
#  سحب الشجرة
# ─────────────────────────────────────────────────────────────────────────────
def fetch_all_pages(cid, max_pages=40):
    out = []
    meta = None
    for p in range(1, max_pages + 1):
        j = api_get("%scategory/%s?page=%d" % (API_PREFIX, cid, p))
        d = j.get("data") or {}
        if not isinstance(d, dict):
            break
        meta = d
        out.extend(d.get("items") or [])
        try:
            pages = int((d.get("pagination") or {}).get("pages") or 1)
        except Exception:
            pages = 1
        if p >= pages:
            break
    return meta or {}, out


def crawl(threads=24, max_cats=None, quiet=False):
    roots = (api_get(API_PREFIX + "main?page=1").get("data") or [])
    root_ids = [r["id"] for r in roots]
    if not quiet:
        log("[1/3] أقسام رئيسية: %d" % len(roots))

    subs = set()
    lock = threading.Lock()

    def grab_root(rid):
        try:
            meta, items = fetch_all_pages(rid)
        except Exception:
            return []
        if meta.get("type") == "category":
            return [x["id"] for x in items if x.get("id")]
        with lock:
            for it in items:
                it["_type"] = meta.get("type")
                it["_cat"] = rid
                it["_catname"] = meta.get("name", "")
        return []

    with ThreadPoolExecutor(threads) as ex:
        for res in ex.map(grab_root, root_ids):
            subs.update(res)

    subs = sorted(subs)
    if max_cats:
        subs = subs[:max_cats]
    if not quiet:
        log("[2/3] أقسام فرعية: %d" % len(subs))

    items = []
    done = [0]

    def grab_sub(cid):
        try:
            meta, its = fetch_all_pages(cid)
        except Exception:
            meta, its = {}, []
        if meta.get("type") == "category":      # مستوى تالت
            more = [x["id"] for x in its if x.get("id")]
            for m in more[:60]:
                pass
            return meta, [], more
        return meta, its, []

    # مستوى أول
    level2 = []
    with ThreadPoolExecutor(threads) as ex:
        for meta, its, more in ex.map(grab_sub, subs):
            done[0] += 1
            if its:
                for it in its:
                    it["_type"] = it.get("type")
                    it["_cat"] = meta.get("id")
                    it["_catname"] = meta.get("name", "")
                items.extend(its)
            level2.extend(more)
            if not quiet and done[0] % 500 == 0:
                log("    ... %d/%d قسم · %d عنصر" % (done[0], len(subs), len(items)))

    # مستوى تاني (لو موجود)
    if level2:
        if not quiet:
            log("    مستوى تالت: %d قسم" % len(level2))
        with ThreadPoolExecutor(threads) as ex:
            for meta, its, _ in ex.map(grab_sub, level2):
                for it in its:
                    it["_type"] = it.get("type")
                    it["_cat"] = meta.get("id")
                    it["_catname"] = meta.get("name", "")
                items.extend(its)

    # إزالة التكرار (نفس id ونفس source)
    seen = set()
    uniq = []
    for it in items:
        k = (it.get("id"), it.get("source"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(it)
    items = uniq
    if not quiet:
        log("[3/3] عناصر: %d" % len(items))
    return items


# ─────────────────────────────────────────────────────────────────────────────
#  تفكيك حقل source
# ─────────────────────────────────────────────────────────────────────────────
_HDR_TOKEN = re.compile(r"&?(?=(?:user-agent|referer|cookie|origin|authorization)=)", re.I)


def parse_source(src):
    """يرجّع قائمة مرشّحين: [{'url':..,'referer':..,'headers':{}}]"""
    src = (src or "").strip()
    if not src:
        return []
    if "<F>" in src:
        src = src.split("<F>")[-1].strip()
    for pre in ("urlplayer://", "urlvplayer://"):
        if src.startswith(pre):
            src = src[len(pre):].strip()
    out = []
    for part in src.split("!"):
        part = part.strip()
        if not part:
            continue
        ref = None
        if "<<R>>" in part:
            part, ref = part.split("<<R>>", 1)
            ref = ref.strip()
        hdrs = {}
        if "|" in part:
            seg = part.split("|")
            part = seg[0].strip()
            for s in seg[1:]:
                s = s.strip()
                for tok in re.split(r"&(?=(?:user-agent|referer|cookie|origin|authorization)=)", s, flags=re.I):
                    tok = tok.strip()
                    if "=" not in tok:
                        continue
                    k, v = tok.split("=", 1)
                    if k.lower() in ("user-agent", "referer", "cookie", "origin", "authorization"):
                        hdrs[k.lower()] = v.strip()
        m = re.search(r"https?://[^\s'\"<>]+", part)
        url = m.group(0) if m else part
        url = url.replace("&amp;", "&")
        if ref and "referer" not in hdrs:
            hdrs["referer"] = ref
        if url.startswith("http"):
            out.append({"url": url, "headers": hdrs})
    return out


# ─────────────────────────────────────────────────────────────────────────────
#  الفحص الحقيقي
# ─────────────────────────────────────────────────────────────────────────────
HLS_TYPES = ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl",
             "application/mpegurl", "audio/x-mpegurl")
DASH_TYPES = ("application/dash+xml",)


def _looks_hls(headers, body):
    ct = (headers.get("content-type") or headers.get("Content-Type") or "").lower()
    if any(t in ct for t in HLS_TYPES):
        return True
    return body[:200].lstrip().startswith(b"#EXTM3U")


def _looks_dash(headers, body):
    ct = (headers.get("content-type") or headers.get("Content-Type") or "").lower()
    if any(t in ct for t in DASH_TYPES):
        return True
    return b"<MPD" in body[:600]


def _resolve_uri(base, uri):
    if uri.startswith("http"):
        return uri
    return urllib.parse.urljoin(base, uri)


def _first_segment(manifest_text, murl):
    """أول سيجمنت حقيقي من مانيفست HLS."""
    lines = [l.strip() for l in manifest_text.splitlines() if l.strip()]
    if any(l.startswith("#EXT-X-STREAM-INF") for l in lines):
        for i, l in enumerate(lines):
            if l.startswith("#EXT-X-STREAM-INF"):
                for nxt in lines[i + 1:]:
                    if not nxt.startswith("#"):
                        return _resolve_uri(murl, nxt), "variant"
        return None, None
    for l in lines:
        if l.startswith("#"):
            continue
        return _resolve_uri(murl, l), "segment"
    return None, None


def check_url(url, base_headers=None, timeout=12, deep=True):
    """
    يرجع dict: {'status': ok|manifest|blocked|dead|unreachable|page, 'kind': hls|dash|file|html,
                'headers': {...}, 'note': '...'}
    """
    variants = []
    item_hdr = dict(base_headers or {})
    if item_hdr:
        variants.append(("item", item_hdr))
    variants.append(("browser", {"user-agent": BROWSER_UA,
                                 "referer": item_hdr.get("referer") or urllib.parse.urlsplit(url).scheme + "://" + (urllib.parse.urlsplit(url).hostname or "") + "/"}))
    variants.append(("exo", {"user-agent": EXO_UA}))
    variants.append(("bare", {"user-agent": ""}))

    last = {"status": "unreachable", "note": ""}
    for name, hd in variants:
        hd2 = {k: v for k, v in hd.items() if v}
        try:
            st, headers, body = http_get(url, headers=hd2, timeout=timeout, max_bytes=120000)
        except urllib.error.HTTPError as e:
            code = e.code
            if code in (403, 401, 451):
                last = {"status": "blocked", "note": "HTTP %d" % code}
                continue
            if code in (404, 410):
                return {"status": "dead", "note": "HTTP %d" % code}
            last = {"status": "dead", "note": "HTTP %d" % code}
            continue
        except (urllib.error.URLError, socket.timeout, ssl.SSLError, OSError) as e:
            last = {"status": "unreachable", "note": str(e)[:60]}
            continue

        if st not in (200, 206):
            last = {"status": "dead", "note": "HTTP %s" % st}
            continue

        if _looks_hls(headers, body):
            text = body.decode("utf-8", "replace")
            if not deep:
                return {"status": "ok", "kind": "hls", "via": name, "headers": hd2}
            if "#EXTM3U" not in text[:400]:
                try:
                    _, _, b2 = http_get(url, headers=hd2, timeout=timeout, max_bytes=200000)
                    text = b2.decode("utf-8", "replace")
                except Exception:
                    pass
            seg, kind = _first_segment(text, url)
            if not seg:
                return {"status": "manifest", "kind": "hls", "via": name, "headers": hd2}
            if kind == "variant":
                try:
                    _, h3, b3 = http_get(seg, headers=hd2, timeout=timeout, max_bytes=200000)
                    t3 = b3.decode("utf-8", "replace")
                    seg2, _ = _first_segment(t3, seg)
                    if seg2:
                        seg = seg2
                except Exception:
                    pass
            try:
                _, _, sbody = http_get(seg, headers=hd2, timeout=timeout, max_bytes=4096)
                if len(sbody) > 32:
                    return {"status": "ok", "kind": "hls", "via": name, "headers": hd2,
                            "segment": seg[:120]}
                last = {"status": "manifest", "note": "سيجمنت فاضي"}
            except urllib.error.HTTPError as e:
                last = {"status": "manifest" if e.code in (403, 451) else "dead",
                        "note": "سيجمنت %d" % e.code, "headers": hd2}
            except Exception:
                last = {"status": "manifest", "note": "سيجمنت فشل", "headers": hd2}
            continue

        if _looks_dash(headers, body):
            return {"status": "ok", "kind": "dash", "via": name, "headers": hd2}

        ct = (headers.get("content-type") or "").lower()
        if "html" in ct or body[:200].lstrip().startswith(b"<"):
            html = body.decode("utf-8", "replace")
            m = re.search(r"https?://[^\s'\"<>\\]+?\.m3u8[^\s'\"<>\\]*", html)
            if not m:
                m = re.search(r"(?:src|file|source|url)\s*[:=]\s*['\"]([^'\"]+\.m3u8[^'\"]*)", html)
                if m:
                    cand = _resolve_uri(url, m.group(1))
                    r2 = check_url(cand, base_headers, timeout, deep)
                    r2["kind"] = r2.get("kind", "hls")
                    r2["via_page"] = True
                    return r2
            else:
                r2 = check_url(m.group(0), base_headers, timeout, deep)
                r2["via_page"] = True
                return r2
            last = {"status": "page", "note": "صفحة embed"}
            continue

        if st == 206 or "video" in ct or "octet-stream" in ct or "mp2t" in ct or "mp4" in ct:
            return {"status": "ok", "kind": "file", "via": name, "headers": hd2}

        last = {"status": "page", "note": ct[:30] or "نوع غير معروف"}
    return last


# ─────────────────────────────────────────────────────────────────────────────
#  المخرجات
# ─────────────────────────────────────────────────────────────────────────────
def m3u_line(rec):
    url = rec["url"]
    h = rec.get("headers") or {}
    out = ["#EXTINF:-1 tvg-id=\"%s\" tvg-name=\"%s\" group-title=\"%s\",%s"
           % (rec.get("id", ""), rec.get("name", ""), rec.get("catname", "عام"), rec.get("name", "")),
           "#EXTVLCOPT:http-user-agent=%s" % (h.get("user-agent") or BROWSER_UA)]
    if h.get("referer"):
        out.append("#EXTVLCOPT:http-referrer=%s" % h["referer"])
    if h.get("origin"):
        out.append("#EXTVLCOPT:http-origin=%s" % h["origin"])
    if h.get("cookie"):
        out.append("#EXTVLCOPT:http-cookie=%s" % h["cookie"])
    exth = {k: v for k, v in h.items()}
    if exth:
        out.append("#EXTHTTP:%s" % json.dumps(exth, ensure_ascii=False))
    out.append(url)
    return "\n".join(out)


def write_m3u(path, recs, title):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for r in recs:
            f.write(m3u_line(r) + "\n")
    return path


# ─────────────────────────────────────────────────────────────────────────────
#  السيرفر المحلي (يحقن الهيدرز)
# ─────────────────────────────────────────────────────────────────────────────
def serve(port=8088, working=None, working_file=None):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    recs = working or []
    by_url = {r["url"]: r for r in recs}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            if u.path in ("/", "/list.m3u", "/live.m3u"):
                body = ("#EXTM3U\n" + "\n".join(m3u_line(dict(r, url="http://%s/p?u=%s"
                                                             % (self.headers.get("Host", "127.0.0.1:%d" % port),
                                                                urllib.parse.quote(r["url"], safe=""))))
                                               for r in recs)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path == "/p":
                q = urllib.parse.parse_qs(u.query)
                target = (q.get("u") or [""])[0]
                if not target:
                    self.send_error(400)
                    return
                rec = by_url.get(target, {})
                hd = dict(rec.get("headers") or {})
                try:
                    st, headers, body = http_get(target, headers=hd, timeout=20, max_bytes=2000000)
                    ct = headers.get("content-type") or "application/octet-stream"
                    self.send_response(st)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    self.send_error(502)
                return
            self.send_error(404)

    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    log("سيرفر محلي شغّال على المنفذ %d" % port)
    log("  في VLC/TiviMate:  http://127.0.0.1:%d/list.m3u" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  التشخيص
# ─────────────────────────────────────────────────────────────────────────────
def diag():
    log("=== تشخيص ===")
    try:
        t0 = time.time()
        j = api_get(API_PREFIX + "main?page=1")
        d = j.get("data") or []
        log("  الاتصال: OK  (%.2fs) · أقسام: %d" % (time.time() - t0, len(d)))
    except Exception as e:
        log("  الاتصال: فشل  %s" % e)
        return
    try:
        meta, items = fetch_all_pages("1")
        depth = 0
        while meta.get("type") == "category" and items and depth < 3:
            meta, items = fetch_all_pages(items[0]["id"])
            depth += 1
        log("  قسم تجريبي: %s · %d عنصر" % (meta.get("type"), len(items)))
        if items:
            it = items[0]
            cands = parse_source(it.get("source"))
            log("  أول رابط: %s" % (cands[0]["url"][:90] if cands else "—"))
            if cands:
                r = check_url(cands[0]["url"], cands[0]["headers"])
                log("  نتيجة الفحص: %s %s" % (r.get("status"), r.get("note", "")))
    except Exception as e:
        log("  فحص القسم: فشل %s" % e)


# ─────────────────────────────────────────────────────────────────────────────
#  main
# ─────────────────────────────────────────────────────────────────────────────
def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"checked": {}}


def save_state(st):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except Exception:
        pass


def run_once(args):
    t_start = time.time()
    items = crawl(threads=args.threads, max_cats=args.max_cats, quiet=args.quiet)
    if not items:
        log("مفيش عناصر — راجع --diag")
        return

    with open(RAW_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)

    # تجميع المرشحين (مع إزالة التكرار)
    jobs = []
    seen = set()
    for it in items:
        for c in parse_source(it.get("source")):
            key = c["url"]
            if key in seen:
                continue
            seen.add(key)
            jobs.append({
                "url": key,
                "headers": c["headers"],
                "name": it.get("name", ""),
                "id": it.get("id", ""),
                "type": it.get("_type") or it.get("type") or "",
                "catname": it.get("_catname", ""),
            })

    total = len(jobs)
    if args.direct:
        jobs = [j for j in jobs if re.search(r"\.(m3u8|mpd)(\?|$)", j["url"])]
        log("المباشر بس (.m3u8/.mpd): %d" % len(jobs))
    if args.only:
        want = (args.only == "live")
        jobs = [j for j in jobs if (j.get("type") == "live") == want]
        log("روابط فريدة: %d  ·  بعد الفلتر (%s): %d" % (total, args.only, len(jobs)))
    else:
        log("روابط فريدة: %d" % total)
    if not args.no_check and args.limit:
        jobs = jobs[:args.limit]
        log("هفحص: %d (--limit)" % len(jobs))

    working = []
    stats = {}
    host_fail = {}
    st = load_state()
    checked_before = st.get("checked", {}) if args.resume else {}
    lock = threading.Lock()
    done = [0]
    t0 = time.time()

    if args.no_check:
        for j in jobs:
            j["status"] = "unchecked"
            working.append(j)
    else:
        def work(j):
            host = urllib.parse.urlsplit(j["url"]).hostname or ""
            with lock:
                if host_fail.get(host, 0) >= args.host_limit:
                    return dict(j, status="skipped_host")
                if j["url"] in checked_before:
                    return dict(j, status=checked_before[j["url"]])
            r = check_url(j["url"], j["headers"], timeout=args.timeout, deep=not args.shallow)
            with lock:
                if r.get("status") in ("unreachable", "dead"):
                    host_fail[host] = host_fail.get(host, 0) + 1
                else:
                    host_fail[host] = 0
            out = dict(j)
            out["status"] = r.get("status")
            out["kind"] = r.get("kind")
            out["via"] = r.get("via")
            out["note"] = r.get("note", "")
            if r.get("headers"):
                merged = dict(j["headers"])
                merged.update(r["headers"])
                out["headers"] = merged
            return out

        with ThreadPoolExecutor(args.threads) as ex:
            futs = [ex.submit(work, j) for j in jobs]
            for fu in as_completed(futs):
                try:
                    r = fu.result()
                except Exception as e:
                    continue
                s = r.get("status") or "err"
                stats[s] = stats.get(s, 0) + 1
                if s == "ok":
                    working.append(r)
                done[0] += 1
                if not args.quiet and done[0] % 50 == 0:
                    el = max(0.1, time.time() - t0)
                    log("    فحص %d/%d · شغّال %d · %.1f/ث" % (done[0], len(jobs), len(working), done[0] / el))

        if args.resume:
            for r in working:
                checked_before[r["url"]] = "ok"
            st["checked"] = checked_before
            save_state(st)

    if args.merge:
        prev_f = "%s_working.json" % OUT_PREFIX
        if os.path.exists(prev_f):
            try:
                with open(prev_f, encoding="utf-8") as f:
                    prev = json.load(f)
                have = {r["url"] for r in working}
                for r in prev:
                    if r.get("url") not in have:
                        working.append(r)
            except Exception:
                pass

    # ترتيب: شغّال مؤكد الأول
    live = [r for r in working if r.get("type") == "live"]
    vod = [r for r in working if r.get("type") in ("movie", "series")]

    live_m3u = write_m3u("%s_live.m3u" % OUT_PREFIX, live, "Live")
    vod_m3u = write_m3u("%s_vod.m3u" % OUT_PREFIX, vod, "VOD")
    all_m3u = write_m3u("%s_all.m3u" % OUT_PREFIX, working, "All")

    with open("%s_working.json" % OUT_PREFIX, "w", encoding="utf-8") as f:
        json.dump(working, f, ensure_ascii=False, indent=1)

    kinds = {}
    for r in working:
        kinds[r.get("kind") or "?"] = kinds.get(r.get("kind") or "?", 0) + 1

    rep = []
    rep.append("عائلتنا TV — تقرير السحب والفحص")
    rep.append("=" * 46)
    rep.append(" الوقت: %s" % time.strftime("%Y-%m-%d %H:%M"))
    rep.append(" المدة: %.0f ثانية" % (time.time() - t_start))
    rep.append(" عناصر مسحوبة: %d" % len(items))
    rep.append(" روابط فريدة: %d" % total)
    rep.append(" مفحوصة: %d" % (len(jobs) if not args.no_check else 0))
    rep.append(" شغّال مؤكد: %d" % len(working))
    rep.append("   · بث مباشر: %d" % len(live))
    rep.append("   · أفلام/مسلسلات: %d" % len(vod))
    rep.append(" الأنواع: %s" % ", ".join("%s=%d" % (k, v) for k, v in kinds.items()))
    rep.append(" نتائج الفحص: %s" % ", ".join("%s=%d" % (k, v) for k, v in sorted(stats.items())))
    rep.append("")
    rep.append("دعم المشغلات (على حسب النوع اللي طلع):")
    rep.append("  Kodi / TiviMate / OTT Navigator : HLS + DASH + هيدرز + ClearKey  ✅")
    rep.append("  VLC                             : HLS + هيدرز (DASH ❌)")
    rep.append("  IPTV Smarters                   : HLS ✅ · DASH ⚠️")
    rep.append("  MX Player                       : HLS ⚠️ · هيدرز ❌")
    rep.append("")
    rep.append("ملفات: %s · %s · %s · %s" % (live_m3u, vod_m3u, all_m3u, "%s_working.json" % OUT_PREFIX))
    with open("%s_report.txt" % OUT_PREFIX, "w", encoding="utf-8") as f:
        f.write("\n".join(rep))
    log("\n".join(rep))
    return working


def main():
    global OUT_PREFIX
    ap = argparse.ArgumentParser(description="عائلتنا TV extractor")
    ap.add_argument("--no-check", action="store_true", help="سحب من غير فحص")
    ap.add_argument("--threads", type=int, default=32)
    ap.add_argument("--limit", type=int, default=0, help="حد أقصى لعدد الروابط المفحوصة")
    ap.add_argument("--timeout", type=int, default=12)
    ap.add_argument("--shallow", action="store_true", help="فحص سريع (مانيفست بس)")
    ap.add_argument("--host-limit", type=int, default=6, help="بعد كام فشل نتخطى الهوست")
    ap.add_argument("--max-cats", type=int, default=0)
    ap.add_argument("--resume", action="store_true", help="استكمال من آخر فحص")
    ap.add_argument("--only", choices=["live", "vod"], default="", help="افحص نوع واحد بس")
    ap.add_argument("--merge", action="store_true", help="اضم النتايج مع اللي قبلها")
    ap.add_argument("--direct", action="store_true", help="افحص روابط البث المباشر بس (m3u8/mpd)")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--port", type=int, default=8088)
    ap.add_argument("--watch", type=int, default=0, help="تحديث تلقائي كل N دقيقة")
    ap.add_argument("--diag", action="store_true")
    ap.add_argument("--proxy", default="")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--out", default=OUT_PREFIX)
    args = ap.parse_args()

    OUT_PREFIX = args.out
    if args.proxy:
        os.environ["AELTNA_PROXY"] = args.proxy

    if args.diag:
        diag()
        return

    if args.serve:
        wf = "%s_working.json" % OUT_PREFIX
        recs = []
        if os.path.exists(wf):
            with open(wf, encoding="utf-8") as f:
                recs = json.load(f)
        if not recs:
            log("مفيش نتائج محفوظة — هعمل سحب سريع الأول")
            recs = run_once(args)
        serve(args.port, recs)
        return

    if args.watch:
        while True:
            try:
                run_once(args)
            except Exception as e:
                log("خطأ في الدورة: %s" % e)
            log("دورة تانية بعد %d دقيقة" % args.watch)
            time.sleep(args.watch * 60)
    run_once(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("\nاتوقف")
