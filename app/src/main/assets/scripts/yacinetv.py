#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
====================================================================
 Yacine TV  —  Channel Stream Extractor  (v1.0)
====================================================================
سكربت واحد، stdlib بس  —  يشتغل على Pydroid على طول (مفيش pip install).

بيفكّ طبقات التطبيق بنفسه:
  1) يجيب هوست الـ API من إعدادات Firebase (زي ما التطبيق بيعمل)
  2) يكلّم الـ API ويفكّ التشفير (base64 + XOR بمفتاح التطبيق + توقيت الهيدر)
  3) يلفّ على شجرة الأقسام كلها ويجيب القنوات والستریمات
  4) ينضّف الهيدرز ويحقنها (User-Agent / Referer / Origin / المتصفح الكامل)
  5) يفحص كل رابط فعليًا (مانيفست + أول سيجمنت) ويطلّع الشغال بس
  6) يستخرج مفاتيح فك التشفير (ClearKey kid:key)
  7) يحدّد كل قناة بتتشغّل على أنهي مشغّل
  8) تحديث تلقائي (--watch) + سيرفر محلي بيحقن الهيدرز (--serve)

الاستخدام:
  python yacinetv.py                      # تشغيل كامل
  python yacinetv.py --check 60            # فحص أسرع
  python yacinetv.py --limit 30            # تجربة سريعة
  python yacinetv.py --watch 15            # تحديث كل 15 دقيقة
  python yacinetv.py --serve 8088          # سيرفر بيحقن الهيدرز
  python yacinetv.py --diag                # تشخيص الأعطال
  python yacinetv.py --players             # تقرير المشغّلات
====================================================================
"""

import argparse
import base64
import gzip
import io
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

VERSION = "1.0"

# --------------------------------------------------------------------
# ثوابت التطبيق (اتفكّت من الـ APK: ver3.ycntivi.off  v3.1)
# --------------------------------------------------------------------
XOR_KEY = b"c!xZj+N9&G@Ev@vw"          # libpk-lib.so :: crpt()
PKG = "ver3.ycntivi.off"

FIREBASE_PROJECT = "ycntv-7a08e"
FIREBASE_APP_ID = "1:692330584196:android:68ea9f0c920aa17904cad1"
FIREBASE_KEY = "AIzaSyDRKL14PPiXzk7qNUNLgV2IsjasxNpWLeU"
FIREBASE_RC_KEY = "fbConfig"           # مفتاح يخزّن فيه الهوست

DEFAULT_HOSTS = [
    "def90.ycnapi.com",
]

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

API_UA = "okhttp/4.12.0"

# محارف خفية بتحشيها السيرفرات في الهيدرز (بتكسّر Latin-1)
JUNK_ORD = {
    0x00A0, 0x115F, 0x1160, 0x180E, 0x200B, 0x200C, 0x200D, 0x200E,
    0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2060, 0x2061,
    0x2062, 0x2063, 0x2064, 0x2066, 0x2067, 0x2068, 0x2069,
    0x3164, 0xFEFF, 0xFFA0,
}


# ====================================================================
#  أدوات مساعدة
# ====================================================================
def clean_text(t):
    """يشيل المحارف الخفية/التحكم اللي بتكسّر الهيدرز."""
    if not t:
        return ""
    out = []
    for ch in str(t):
        o = ord(ch)
        if o in JUNK_ORD:
            continue
        if o < 0x20 and ch not in "\t":
            continue
        if unicodedata.category(ch) == "Cf":
            continue
        out.append(ch)
    return "".join(out).strip()


def b64d(s):
    s = s.strip()
    s += b"=" * (-len(s) % 4)
    return base64.b64decode(s)


def b64u(s):
    return base64.urlsafe_b64encode(s).decode().rstrip("=")


def b64ud(s):
    s = s.encode() if isinstance(s, str) else s
    return base64.urlsafe_b64decode(s + b"=" * (-len(s) % 4))


def xor_decrypt(data, t):
    key = XOR_KEY + str(t).encode()
    n = len(key)
    return bytes(b ^ key[i % n] for i, b in enumerate(data))


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.0f%s" % (n, u)
        n /= 1024.0
    return "%.1fTB" % n


# ====================================================================
#  عميل HTTP
# ====================================================================
class Http:
    def __init__(self, timeout=15, insecure=True):
        self.timeout = timeout
        if insecure:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        else:
            self.ctx = ssl.create_default_context()

    def request(self, url, headers=None, method="GET", rng=None, read=0):
        """يرجّع (status, headers, body_bytes). بيرفع استثناء لو فشل."""
        h = {"Accept-Encoding": "identity"}
        if headers:
            h.update(headers)
        if rng:
            h["Range"] = rng
        req = urllib.request.Request(url, headers=h, method=method)
        resp = urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx)
        body = resp.read(read) if read else resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip" and body:
            try:
                body = gzip.decompress(body)
            except Exception:
                pass
        elif enc == "deflate" and body:
            try:
                body = zlib.decompress(body)
            except Exception:
                pass
        return resp.status, dict(resp.headers), body

    def open_stream(self, url, headers=None):
        h = {"Accept-Encoding": "identity"}
        if headers:
            h.update(headers)
        req = urllib.request.Request(url, headers=h)
        return urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx)


# ====================================================================
#  عميل الـ API
# ====================================================================
class Api:
    def __init__(self, host=None, timeout=20, verbose=True):
        self.hosts = []
        if host:
            self.hosts.append(host)
        for h in DEFAULT_HOSTS:
            if h not in self.hosts:
                self.hosts.append(h)
        self.http = Http(timeout=timeout)
        self.verbose = verbose
        self._lock = threading.Lock()
        self.stats = {"ok": 0, "fail": 0}

    # --- اكتشاف الهوست من Firebase Remote Config -------------------
    def discover_hosts(self):
        found = []
        try:
            iid = base64.b16encode(os.urandom(8)).decode()
            iid = iid + "0" * 16
            body = json.dumps({
                "app_id": FIREBASE_APP_ID,
                "app_instance_id": iid,
                "package_name": PKG,
            }).encode()
            url = ("https://firebaseremoteconfig.googleapis.com/v1/projects/%s"
                   "/namespaces/firebase:fetch?key=%s" % (FIREBASE_PROJECT, FIREBASE_KEY))
            st, hd, raw = self.http.request(
                url, {"Content-Type": "application/json", "User-Agent": API_UA},
                method="POST", read=0)
            pass
        except Exception:
            raw = b""
        if raw:
            try:
                j = json.loads(raw.decode("utf-8", "replace"))
                ent = j.get("entries") or {}
                for k in ("defaults", "tv_defaults"):
                    v = ent.get(k)
                    if v and isinstance(v, str):
                        v = v.strip().replace("https://", "").replace("http://", "").strip("/")
                        if v:
                            found.append(v)
            except Exception:
                pass
        for h in found:
            if h not in self.hosts:
                self.hosts.insert(0, h)
        return self.hosts

    # --- نداء الـ API مع فك التشفير --------------------------------
    def get(self, path, tries=3):
        path = path.lstrip("/")
        last = None
        for attempt in range(tries):
            for scheme in ("https", "http"):
                for host in self.hosts[:3]:
                    url = "%s://%s/api/%s" % (scheme, host, path)
                    try:
                        st, hd, raw = self.http.request(
                            url, {"User-Agent": API_UA, "Accept": "application/json"})
                        if st != 200 or not raw:
                            last = "HTTP %s" % st
                            continue
                        t = hd.get("t") or hd.get("T") or ""
                        if not t:
                            t = str(int(time.time() * 1000))[:10]
                        txt = xor_decrypt(b64d(raw), t)
                        obj = json.loads(txt.decode("utf-8", "replace"))
                        with self._lock:
                            self.stats["ok"] += 1
                        return obj
                    except Exception as e:
                        last = str(e)[:120]
            time.sleep(0.4 * (attempt + 1))
        with self._lock:
            self.stats["fail"] += 1
        return {"_err": last}

    # --- الشجرة كاملة ---------------------------------------------
    def crawl(self, limit=0, progress=None):
        tree = self.get("categories")
        cats = tree.get("data") or []
        if not cats:
            return [], {}, {}

        # اتساع الشجرة
        leaves, nodes, seen = [], list(cats), set()
        while nodes:
            c = nodes.pop(0)
            cid = str(c.get("id"))
            if cid in seen:
                continue
            seen.add(cid)
            sub = self.get("categories/%s" % cid).get("data") or []
            if sub:
                for s in sub:
                    s["_parent"] = c.get("name") or ""
                nodes.extend(sub)
            else:
                leaves.append(c)
            if progress and len(seen) % 10 == 0:
                progress("الأقسام: %d" % len(seen))

        # القنوات
        chans = {}
        for c in leaves:
            cid = str(c.get("id"))
            r = self.get("categories/%s/channels" % cid)
            for ch in (r.get("data") or []):
                k = str(ch.get("id"))
                if k not in chans:
                    chans[k] = ch
                    chans[k]["_cat"] = c.get("name") or ""
            if limit and len(chans) >= limit:
                break
            if progress:
                progress("القنوات: %d" % len(chans))

        ids = list(chans.keys())
        if limit:
            ids = ids[:limit]

        # الستریمات
        streams = {}
        done = [0]
        lock = threading.Lock()

        def work(cid):
            r = self.get("channel/%s" % cid)
            with lock:
                done[0] += 1
                if progress and done[0] % 75 == 0:
                    progress("الستریمات: %d/%d" % (done[0], len(ids)))
            return cid, (r.get("data") or [])

        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(work, c) for c in ids]
            for f in as_completed(futs):
                try:
                    cid, arr = f.result()
                    streams[cid] = arr
                except Exception:
                    pass
        return cats, chans, streams


# ====================================================================
#  تنظيف الستریم + الهيدرز + المشغّلات
# ====================================================================
URL_KIND = {"m3u8": "HLS", "mpd": "DASH", "mp4": "MP4", "mkv": "MKV",
            "ts": "TS", "webm": "WEBM", "mp3": "MP3", "aac": "AAC",
            "flv": "FLV", "3gp": "3GP"}


def split_stream_url(raw):
    """يفصل 'url$$type'  ->  (url, type)"""
    if not raw:
        return "", ""
    if "$$" in raw:
        a, b = raw.split("$$", 1)
        return a.strip(), b.strip()
    return raw.strip(), ""


def detect_kind(url, hint=""):
    u = (url or "").lower()
    path = u.split("?")[0]
    m = re.search(r"\.([a-z0-9]{2,5})$", path)
    ext = m.group(1) if m else ""
    if ext in URL_KIND:
        return URL_KIND[ext]
    h = (hint or "").lower()
    if "m3u8" in h or "hls" in h:
        return "HLS"
    if "mpd" in h or "dash" in h:
        return "DASH"
    if "get_video" in h:
        return "MP4"
    return "UNKNOWN"


def build_headers(stream):
    """يطلّع هيدرز نظيفة من بيانات الـ API."""
    raw = stream.get("headers") or {}
    ua = clean_text(raw.get("User-Agent") or stream.get("user_agent") or "")
    if len(ua) < 20 or ua.count(" ") > 6:
        ua = DEFAULT_UA
    ref = clean_text(raw.get("Referer") or stream.get("referer") or "")
    h = {"User-Agent": ua}
    if ref:
        h["Referer"] = ref
    for k, v in raw.items():
        k2 = clean_text(k)
        v2 = clean_text(v)
        if not k2 or not v2 or k2.lower() in ("user-agent", "referer"):
            continue
        h[k2] = v2
    return h


def header_profiles(base):
    """4 ملفات هيدرز بترتيب التجربة (حقن تدريجي)."""
    ua = base.get("User-Agent") or DEFAULT_UA
    ref = base.get("Referer") or ""
    origin = ""
    if ref:
        p = urllib.parse.urlsplit(ref)
        if p.scheme and p.netloc:
            origin = "%s://%s" % (p.scheme, p.netloc)

    full = {
        "User-Agent": ua,
        "Accept": "*/*",
        "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
    }
    if ref:
        full["Referer"] = ref
    if origin:
        full["Origin"] = origin

    return [
        ("api", dict(base)),
        ("browser", full),
        ("player", {"User-Agent": "ExoPlayerLib/2.18.1", "Accept": "*/*"}),
        ("bare", {}),
    ]


# ---------------- مصفوفة المشغّلات ----------------
PLAYERS = ["VLC", "Kodi", "TiviMate", "OTT Navigator", "IPTV Smarters", "MX Player"]


def player_support(kind, drm_type, need_headers):
    """يرجّع (قائمة مشغّلات مدعومة, ملاحظة)"""
    ok = []
    note = ""
    drm = (drm_type or "").lower()

    if kind == "HLS":
        if drm in ("", "none"):
            ok = ["VLC", "Kodi", "TiviMate", "OTT Navigator", "IPTV Smarters"]
            note = "HLS عادي" + (" + هيدرز" if need_headers else "")
        elif drm == "clearkey":
            ok = ["Kodi", "TiviMate", "OTT Navigator"]
            note = "HLS + ClearKey"
        elif drm == "widevine":
            ok = ["Kodi"]
            note = "HLS + Widevine (محتاج inputstream.adaptive)"
        else:
            ok = ["Kodi"]
            note = "HLS + %s" % drm
    elif kind == "DASH":
        ok = ["Kodi", "TiviMate", "OTT Navigator"]
        note = "DASH" + (" + ClearKey" if drm == "clearkey" else "")
    elif kind in ("MP4", "MKV", "WEBM", "FLV", "3GP", "TS"):
        ok = ["VLC", "Kodi", "TiviMate", "OTT Navigator", "IPTV Smarters", "MX Player"]
        note = "ملف مباشر"
    elif kind == "WEB":
        ok = []
        note = "صفحة ويب / تويتير / يوتيوب  — مشروع IPTV مش بيفتحها"
    else:
        ok = ["VLC", "Kodi", "TiviMate", "OTT Navigator"]
        note = "نوع غير معروف"

    if need_headers and "MX Player" in ok:
        ok.remove("MX Player")
        note += " — MX مش بيحقن هيدرز"
    return ok, note


# ====================================================================
#  فحص الروابط
# ====================================================================
class Checker:
    def __init__(self, timeout=12, workers=40, deep=True):
        self.http = Http(timeout=timeout)
        self.workers = workers
        self.deep = deep

    # ---- جلب مع تجربة ملفات الهيدرز ----
    def fetch(self, url, profiles, read=0, rng=None):
        err = ""
        for name, h in profiles:
            try:
                st, hd, body = self.http.request(url, h, rng=rng, read=read)
                if st in (200, 206):
                    return st, hd, body, name
                err = "HTTP %s" % st
            except urllib.error.HTTPError as e:
                err = "HTTP %s" % e.code
                if e.code in (401, 403, 404, 410, 451):
                    continue
            except socket.timeout:
                err = "timeout"
            except Exception as e:
                err = str(e)[:60]
        return 0, {}, b"", err

    # ---- فحص HLS ----
    def check_hls(self, url, profiles):
        st, hd, body, prof = self.fetch(url, profiles, read=262144)
        if not st:
            return {"ok": False, "reason": prof or "unreachable"}
        txt = body.decode("utf-8", "replace")
        if "#EXTM3U" not in txt:
            ct = (hd.get("Content-Type") or "").lower()
            if "mpegurl" in ct:
                return {"ok": True, "reason": "manifest", "profile": prof}
            return {"ok": False, "reason": "not m3u8"}
        # master playlist -> variant
        if "#EXT-X-STREAM-INF" in txt:
            variants = []
            lines = txt.splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("#EXT-X-STREAM-INF"):
                    bw = 0
                    m = re.search(r"BANDWIDTH=(\d+)", ln)
                    if m:
                        bw = int(m.group(1))
                    for nx in lines[i + 1:]:
                        nx = nx.strip()
                        if nx and not nx.startswith("#"):
                            variants.append((bw, nx))
                            break
            if variants:
                variants.sort(reverse=True)
                sub = urllib.parse.urljoin(url, variants[0][1])
                st2, hd2, b2, prof2 = self.fetch(sub, profiles, read=131072)
                if not st2 or "#EXTM3U" not in b2.decode("utf-8", "replace"):
                    return {"ok": False, "reason": "variant fail"}
                txt = b2.decode("utf-8", "replace")
                url = sub
        # أول سيجمنت
        seg = None
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                seg = ln
                break
        if not seg:
            return {"ok": True, "reason": "live (no segment yet)", "profile": prof}
        seg_url = urllib.parse.urljoin(url, seg)
        st3, hd3, b3, prof3 = self.fetch(seg_url, profiles, read=2048,
                                        rng="bytes=0-2047")
        if st3 in (200, 206) and len(b3) > 0:
            ct = (hd3.get("Content-Type") or "").lower()
            if "text/html" in ct and b"<html" in b3[:200].lower():
                return {"ok": False, "reason": "segment html"}
            return {"ok": True, "reason": "segment %s" % human(len(b3)),
                    "profile": prof3}
        return {"ok": False, "reason": "segment fail"}

    # ---- فحص DASH ----
    def check_dash(self, url, profiles):
        st, hd, body, prof = self.fetch(url, profiles, read=131072)
        if not st:
            return {"ok": False, "reason": prof or "unreachable"}
        txt = body.decode("utf-8", "replace")
        if "<MPD" not in txt:
            return {"ok": False, "reason": "not mpd"}
        return {"ok": True, "reason": "mpd", "profile": prof}

    # ---- فحص ملف مباشر ----
    def check_file(self, url, profiles):
        st, hd, body, prof = self.fetch(url, profiles, read=2048, rng="bytes=0-2047")
        if st in (200, 206) and len(body) > 0:
            ct = (hd.get("Content-Type") or "").lower()
            if "text/html" in ct and b"<html" in body[:200].lower():
                return {"ok": False, "reason": "html page"}
            return {"ok": True, "reason": "file", "profile": prof}
        return {"ok": False, "reason": prof or "unreachable"}

    def check(self, url, kind, profiles):
        try:
            if kind == "HLS":
                r = self.check_hls(url, profiles)
            elif kind == "DASH":
                r = self.check_dash(url, profiles)
            elif kind == "WEB":
                return {"ok": False, "reason": "web page"}
            else:
                r = self.check_file(url, profiles)
            r["detected"] = kind
            return r
        except Exception as e:
            return {"ok": False, "reason": str(e)[:60]}


# ====================================================================
#  مستخرج صفحات الويب (url_type 4/5/6)
# ====================================================================
_STREAM_RE = re.compile(
    r'''(?:https?:)?//[^\s"'<>\\]+?\.(?:m3u8|mpd)(?:\?[^\s"'<>\\]*)?''', re.I)
_IFRAME_RE = re.compile(r'''<iframe[^>]+src=["']([^"']+)["']''', re.I)


def resolve_web_page(url, headers, timeout=15, depth=1):
    """يدوّر على رابط بث مباشر (m3u8/mpd) جوه صفحة مشغّل. يرجّع (url, kind) أو (None, None)."""
    if any(x in url for x in ("youtube.com", "youtu.be", "twitter.com", "x.com")):
        return None, None
    hh = Http(timeout=timeout)
    try:
        st, hd, raw = hh.request(url, headers, read=400000)
        if st != 200:
            return None, None
    except Exception:
        return None, None

    txt = raw.decode("utf-8", "replace")
    txt = txt.replace("\\/", "/").replace("\\u0026", "&")

    found = _STREAM_RE.findall(txt)
    if found:
        cand = found[0]
        if cand.startswith("//"):
            cand = "https:" + cand
        kind = "DASH" if ".mpd" in cand.lower() else "HLS"
        return cand, kind

    if depth > 0:
        for src in _IFRAME_RE.findall(txt)[:3]:
            nxt = urllib.parse.urljoin(url, src)
            if nxt == url:
                continue
            u2, k2 = resolve_web_page(nxt, headers, timeout, depth - 1)
            if u2:
                return u2, k2
    return None, None


# ====================================================================
#  بناء العناصر النهائية
# ====================================================================
def build_items(chans, streams, check=True, workers=40, progress=None):
    items, seen = [], set()
    total = 0

    # تجهيز
    for cid, arr in streams.items():
        ch = chans.get(cid) or {}
        cname = clean_text(ch.get("name") or cid)
        cat = clean_text(ch.get("_cat") or "")
        for st in (arr or []):
            total += 1
            raw = st.get("url") or ""
            url, hint = split_stream_url(raw)
            if not url:
                items.append({
                    "channel": cname, "category": cat, "channel_id": cid,
                    "name": clean_text(st.get("name") or "1"),
                    "url": "", "kind": "EMPTY", "ok": False,
                    "reason": "رابط فاضي في السيرفر", "players": [], "note": "",
                    "headers": {}, "drm": None,
                })
                continue
            kind = detect_kind(url, hint)
            ut = st.get("url_type")
            if ut in (4, 5, 6):
                kind = "WEB"
            if any(x in url for x in ("youtube.com", "youtu.be", "twitter.com", "x.com")):
                kind = "WEB"
            hdr = build_headers(st)
            drm = st.get("drm") or None
            items.append({
                "channel": cname, "category": cat, "channel_id": cid,
                "name": clean_text(st.get("name") or "1"),
                "url": url, "kind": kind, "ok": None, "reason": "",
                "players": [], "note": "", "headers": hdr,
                "drm": drm, "url_type": st.get("url_type"),
            })

    if not check:
        for it in items:
            it["ok"] = True
        return items, total

    # فحص متوازي
    ck = Checker(workers=workers)
    done = [0]
    lock = threading.Lock()

    def work(it):
        if it["kind"] == "EMPTY":
            return it, {"ok": False, "reason": it["reason"]}
        prof = header_profiles(it["headers"])
        if it["kind"] == "WEB":
            u2, k2 = resolve_web_page(it["url"], prof[1][1])
            if u2:
                it["url"] = u2
                it["kind"] = k2
                it["resolved"] = True
            else:
                return it, {"ok": False, "reason": "web page (مفيش بث مباشر)"}
        r = ck.check(it["url"], it["kind"], prof)
        return it, r

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, it) for it in items]
        for f in as_completed(futs):
            try:
                it, r = f.result()
            except Exception:
                continue
            it["ok"] = bool(r.get("ok"))
            it["reason"] = r.get("reason") or ""
            it["profile"] = r.get("profile") or ""
            with lock:
                done[0] += 1
                if progress and done[0] % 100 == 0:
                    progress("الفحص: %d/%d" % (done[0], len(items)))
    return items, total


def retry_failed(items, api, workers=20, progress=None):
    """الروابط اللي رجعت 403/401/502... نجيب لها توكن جديد من الـ API ونعيد الفحص."""
    need = {}
    for it in items:
        if it.get("ok") or it["kind"] in ("EMPTY", "WEB"):
            continue
        r = (it.get("reason") or "")
        if not any(x in r for x in ("403", "401", "502", "variant", "segment",
                                    "timeout", "Tunnel", "SSL", "timed out")):
            continue
        need.setdefault(it["channel_id"], []).append(it)
    if not need:
        return 0

    fresh = {}
    for i, cid in enumerate(need):
        d = api.get("channel/%s" % cid)
        fresh[cid] = d.get("data") or []
        if progress and i % 30 == 0:
            progress("تجديد التوكن: %d/%d" % (i, len(need)))

    ck = Checker(workers=workers)
    fixed = 0
    for cid, arr in fresh.items():
        by_url = {}
        by_name = {}
        for s in arr:
            u, _ = split_stream_url(s.get("url") or "")
            if u:
                by_url[u] = s
            by_name[clean_text(s.get("name") or "1")] = s
        for it in need.get(cid, []):
            cand = by_url.get(it["url"]) or by_name.get(it["name"])
            if not cand:
                continue
            u, hint = split_stream_url(cand.get("url") or "")
            if not u:
                continue
            it["url"] = u
            it["kind"] = detect_kind(u, hint)
            it["headers"] = build_headers(cand)
            it["drm"] = cand.get("drm")
            it["drm_type"] = ((cand.get("drm") or {}).get("type") or "").lower()
            r = ck.check(u, it["kind"], header_profiles(it["headers"]))
            it["ok"] = bool(r.get("ok"))
            it["reason"] = r.get("reason") or ""
            it["profile"] = r.get("profile") or ""
            if it["ok"]:
                fixed += 1
    return fixed


def enrich(items):
    for it in items:
        drm_type = ""
        if it.get("drm"):
            drm_type = (it["drm"].get("type") or "").lower()
        need_h = bool(it["headers"].get("Referer"))
        pl, note = player_support(it["kind"], drm_type, need_h)
        it["players"] = pl
        it["note"] = note
        it["drm_type"] = drm_type
    return items


# ====================================================================
#  الكتابة
# ====================================================================
def write_m3u(path, items, title="YACINE TV", only_ok=True):
    lines = ['#EXTM3U x-tvg-url=""']
    for it in items:
        if only_ok and not it.get("ok"):
            continue
        if not it.get("url"):
            continue
        name = "%s — %s" % (it["channel"], it["name"]) if it["name"] not in ("1", "") else it["channel"]
        if it.get("category"):
            name = "[%s] %s" % (it["category"], name)
        lines.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" group-title="%s",%s'
                     % (it["channel_id"], it["channel"], it.get("category") or "", name))
        for k, v in (it["headers"] or {}).items():
            if k.lower() in ("user-agent", "referer", "origin"):
                lines.append("#EXTVLCOPT:http-%s=%s" % (k.lower(), v))
        if it.get("drm") and it["drm"].get("type", "").lower() == "clearkey":
            try:
                kd = json.loads(it["drm"].get("license") or "{}")
                for k in kd.get("keys") or []:
                    kid = k.get("kid") or ""
                    key = k.get("k") or ""
                    if kid and key:
                        lines.append('#KODIPROP:inputstream.adaptive.license_type=clearkey')
                        lines.append('#KODIPROP:inputstream.adaptive.license_key=%s:%s' % (kid, key))
            except Exception:
                pass
        lines.append(it["url"])
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def write_txt(path, items):
    with open(path, "w", encoding="utf-8") as f:
        for it in items:
            if not it.get("ok"):
                continue
            f.write("%s\t%s\t%s\t%s\n" % (
                it["channel"], it["name"], it["kind"],
                json.dumps(it["headers"], ensure_ascii=False)))
            f.write("%s\n" % it["url"])


def write_keys(path, items):
    keys = {}
    for it in items:
        d = it.get("drm")
        if not d:
            continue
        if (d.get("type") or "").lower() != "clearkey":
            continue
        try:
            kd = json.loads(d.get("license") or "{}")
        except Exception:
            continue
        for k in kd.get("keys") or []:
            kid, key = k.get("kid"), k.get("k")
            if kid and key:
                keys.setdefault(kid, {"key": key, "channels": []})
                keys[kid]["channels"].append(it["channel"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(keys, f, ensure_ascii=False, indent=1)
    return keys


def write_report(path, items, total, meta):
    ok = [i for i in items if i.get("ok")]
    bad = [i for i in items if not i.get("ok")]
    reasons = {}
    for i in bad:
        r = i.get("reason") or "غير معروف"
        r = re.sub(r"\d{3}", "4xx/5xx", r)[:40]
        reasons[r] = reasons.get(r, 0) + 1

    kinds = {}
    for i in ok:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1

    # تغطية المشغّلات
    pl = {}
    for i in ok:
        for p in i["players"]:
            pl[p] = pl.get(p, 0) + 1

    rep = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": VERSION,
        "api_host": meta.get("host"),
        "categories": meta.get("cats"),
        "channels": meta.get("chans"),
        "streams_total": total,
        "streams_working": len(ok),
        "streams_failed": len(bad),
        "kinds": kinds,
        "fail_reasons": reasons,
        "player_coverage": pl,
        "items": items,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return rep


def write_summary_txt(path, rep, items):
    ok = [i for i in items if i.get("ok")]
    L = []
    L.append("=" * 62)
    L.append(" Yacine TV  —  تقرير القنوات  (v%s)" % VERSION)
    L.append("=" * 62)
    L.append("التاريخ        : %s" % rep["generated"])
    L.append("هوست الـ API   : %s" % rep.get("api_host"))
    L.append("الأقسام        : %s" % rep.get("categories"))
    L.append("القنوات        : %s" % rep.get("channels"))
    L.append("إجمالي الروابط : %s" % rep["streams_total"])
    L.append("شغّال          : %s" % rep["streams_working"])
    L.append("مش شغّال       : %s" % rep["streams_failed"])
    L.append("")
    L.append("-" * 62)
    L.append(" تغطية المشغّلات (عدد القنوات الشغالة)")
    L.append("-" * 62)
    for p, n in sorted(rep["player_coverage"].items(), key=lambda x: -x[1]):
        L.append("  %-16s %4d قناة" % (p, n))
    L.append("")
    L.append("-" * 62)
    L.append(" توزيع الأنواع")
    L.append("-" * 62)
    for k, n in sorted(rep["kinds"].items(), key=lambda x: -x[1]):
        L.append("  %-10s %4d" % (k, n))
    L.append("")
    L.append("-" * 62)
    L.append(" أسباب الفشل")
    L.append("-" * 62)
    for k, n in sorted(rep["fail_reasons"].items(), key=lambda x: -x[1])[:12]:
        L.append("  %-34s %4d" % (k, n))
    L.append("")
    L.append("-" * 62)
    L.append(" أول 40 قناة شغالة")
    L.append("-" * 62)
    for it in ok[:40]:
        L.append("  %-28s %-6s %s" % (it["channel"][:28], it["kind"],
                                      ",".join(it["players"][:2])))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


# ====================================================================
#  السيرفر المحلي (حقن الهيدرز + تجديد التوكن)
# ====================================================================
def _items_from(chans, streams):
    items = []
    for cid, arr in (streams or {}).items():
        ch = (chans or {}).get(cid) or {}
        cname = clean_text(ch.get("name") or cid)
        cat = clean_text(ch.get("_cat") or "")
        for s in (arr or []):
            u, hint = split_stream_url(s.get("url") or "")
            if not u:
                continue
            items.append({
                "channel": cname, "category": cat,
                "channel_id": cid, "name": clean_text(s.get("name") or "1"),
                "url": u, "headers": build_headers(s),
                "kind": detect_kind(u, hint),
                "url_type": s.get("url_type"),
                "drm": s.get("drm"),
            })
    return items


def run_server(port, api, chans, streams, ttl=300):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    cache = {"t": time.time(), "items": _items_from(chans, streams)}
    lock = threading.Lock()

    def refresh(force=False):
        with lock:
            stale = (time.time() - cache["t"]) >= ttl
            items = cache["items"]
            busy = cache.get("refreshing")
        if (force or stale) and not busy:
            cache["refreshing"] = True

            def bg():
                try:
                    _, ch2, st2 = api.crawl()
                    if st2:
                        cache["items"] = _items_from(ch2, st2)
                        cache["t"] = time.time()
                except Exception:
                    pass
                finally:
                    cache["refreshing"] = False

            threading.Thread(target=bg, daemon=True).start()
        return items

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            try:
                p = urllib.parse.urlsplit(self.path)
                if p.path in ("/", "/list.m3u", "/live.m3u"):
                    return self.playlist()
                if p.path == "/s":
                    return self.proxy(p)
                self.send_error(404)
            except Exception:
                try:
                    self.send_error(500)
                except Exception:
                    pass

        def playlist(self):
            items = refresh()
            host = self.headers.get("Host") or ("127.0.0.1:%d" % port)
            base = "http://%s" % host
            out = ["#EXTM3U"]
            for it in items:
                h = b64u(json.dumps(it["headers"], ensure_ascii=False).encode())
                pu = "%s/s?u=%s&h=%s" % (base, b64u(it["url"].encode()), h)
                out.append('#EXTINF:-1 tvg-name="%s" group-title="Yacine",%s — %s'
                           % (it["channel"], it["channel"], it["name"]))
                out.append(pu)
            data = ("\n".join(out) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def proxy(self, p):
            q = urllib.parse.parse_qs(p.query)
            u = b64ud(q.get("u", [""])[0]).decode()
            h = json.loads(b64ud(q.get("h", [""])[0]).decode() or "{}")
            if not u:
                return self.send_error(400)
            hh = Http(timeout=20)
            try:
                r = hh.open_stream(u, h)
            except Exception:
                return self.send_error(502)
            ct = r.headers.get("Content-Type") or "application/octet-stream"
            data = r.read()
            # إعادة كتابة مانيفست
            if "mpegurl" in ct.lower() or u.split("?")[0].endswith(".m3u8"):
                host = self.headers.get("Host") or ("127.0.0.1:%d" % port)
                base = "http://%s" % host
                txt = data.decode("utf-8", "replace")
                hb = b64u(json.dumps(h, ensure_ascii=False).encode())
                lines = []
                for ln in txt.splitlines():
                    s = ln.strip()
                    if s and not s.startswith("#"):
                        absu = urllib.parse.urljoin(u, s)
                        lines.append("%s/s?u=%s&h=%s" % (base, b64u(absu.encode()), hb))
                    elif s.startswith("#EXT-X-KEY") and "URI=" in s:
                        m = re.search(r'URI="([^"]+)"', s)
                        if m:
                            absu = urllib.parse.urljoin(u, m.group(1))
                            s = s.replace(m.group(1),
                                          "%s/s?u=%s&h=%s" % (base, b64u(absu.encode()), hb))
                        lines.append(s)
                    else:
                        lines.append(ln)
                data = ("\n".join(lines) + "\n").encode()
                ct = "application/vnd.apple.mpegurl"
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    srv.daemon_threads = True
    print("")
    print("  السيرفر شغّال  ->  http://127.0.0.1:%d/list.m3u" % port)
    print("  حطّ الرابط ده في VLC / TiviMate / OTT")
    print("  (بيجدّد التوكن ويحقن الهيدرز لوحده كل طلب)")
    print("  Ctrl+C للإيقاف")
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  خلاص، وقفت.")


# ====================================================================
#  التشخيص
# ====================================================================
def diag(api):
    print("=" * 58)
    print(" تشخيص Yacine TV")
    print("=" * 58)
    print("Python   :", sys.version.split()[0])
    print("المنصة   :", sys.platform)
    print("")

    print("[1] اكتشاف الهوست من Firebase ...")
    hosts = api.discover_hosts()
    print("    الهوستات:", ", ".join(hosts) or "فاضي")
    print("")

    print("[2] اختبار الـ API ...")
    for h in hosts[:3]:
        for scheme in ("https", "http"):
            try:
                u = "%s://%s/api/categories" % (scheme, h)
                hh = Http(timeout=12)
                st, hd, raw = hh.request(u, {"User-Agent": API_UA})
                t = hd.get("t") or hd.get("T") or ""
                ok = False
                try:
                    j = json.loads(xor_decrypt(b64d(raw), t).decode())
                    ok = "data" in j
                except Exception:
                    ok = False
                print("    %-8s %-28s HTTP %s  فك التشفير: %s"
                      % (scheme, h, st, "تمام" if ok else "فشل"))
            except Exception as e:
                print("    %-8s %-28s خطأ: %s" % (scheme, h, str(e)[:50]))
    print("")

    print("[3] اختبار قناة واحدة ...")
    cats, chans, streams = api.crawl(limit=3)
    print("    أقسام: %d | قنوات: %d" % (len(cats), len(chans)))
    n = sum(len(v) for v in streams.values())
    print("    ستریمات: %d" % n)
    for cid, arr in list(streams.items())[:2]:
        for s in arr[:2]:
            u, hint = split_stream_url(s.get("url") or "")
            print("      %s  %s" % (detect_kind(u, hint), (u or "")[:70]))
    print("")
    print(" خلص التشخيص.")


# ====================================================================
#  main
# ====================================================================
def run_once(args, outdir):
    t0 = time.time()
    api = Api(host=args.host)

    def prog(msg):
        if not args.quiet:
            print("  %s" % msg)
            sys.stdout.flush()

    print("")
    print("=" * 58)
    print(" Yacine TV  —  سحب القنوات  (v%s)" % VERSION)
    print("=" * 58)

    print("[1/5] اكتشاف هوست الـ API ...")
    hosts = api.discover_hosts()
    print("      الهوست: %s" % (hosts[0] if hosts else "؟"))

    print("[2/5] لفّ على شجرة الأقسام والقنوات ...")
    cats, chans, streams = api.crawl(limit=args.limit, progress=prog)
    if not chans:
        print("")
        print("  !! مقدرتش أجيب القنوات  —  شغّل:  python yacinetv.py --diag")
        return None

    print("[3/5] تنظيف الهيدرز وتجهيز الروابط ...")
    items, total = build_items(chans, streams, check=False)
    print("      إجمالي: %d رابط في %d قناة" % (total, len(chans)))

    if args.no_check:
        print("[4/5] تخطّي الفحص (--no-check)")
    else:
        print("[4/5] فحص الروابط فعليًا (%d بالتوازي) ..." % args.check)
        items, total = build_items(chans, streams, check=True,
                                   workers=args.check, progress=prog)
        if not args.no_retry:
            print("      إعادة فحص المرفوضين بتوكن جديد ...")
            fixed = retry_failed(items, api, workers=args.check, progress=prog)
            if fixed:
                print("      اتصلّح: %d" % fixed)

    enrich(items)
    ok = [i for i in items if i.get("ok")]
    print("      شغّال: %d / %d" % (len(ok), total))

    print("[5/5] كتابة الملفات ...")
    os.makedirs(outdir, exist_ok=True)
    p_m3u = os.path.join(outdir, "yacine_live.m3u")
    p_all = os.path.join(outdir, "yacine_all.m3u")
    p_json = os.path.join(outdir, "yacine_channels.json")
    p_keys = os.path.join(outdir, "yacine_keys.json")
    p_rep = os.path.join(outdir, "yacine_report.json")
    p_sum = os.path.join(outdir, "yacine_report.txt")

    write_m3u(p_m3u, ok)
    write_m3u(p_all, items, only_ok=False)
    with open(p_json, "w", encoding="utf-8") as f:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "host": hosts[0] if hosts else "",
                   "channels": chans, "streams": streams}, f,
                  ensure_ascii=False, indent=1)
    keys = write_keys(p_keys, items)
    rep = write_report(p_rep, items, total,
                       {"host": hosts[0] if hosts else "", "cats": len(cats),
                        "chans": len(chans)})
    write_summary_txt(p_sum, rep, items)

    print("")
    print("=" * 58)
    print(" خلص في %.0f ثانية" % (time.time() - t0))
    print("=" * 58)
    print(" شغّال          : %d/%d" % (len(ok), total))
    print(" HLS            : %d" % rep["kinds"].get("HLS", 0))
    print(" DASH           : %d" % rep["kinds"].get("DASH", 0))
    print(" MP4            : %d" % sum(v for k, v in rep["kinds"].items()
                                     if k in ("MP4", "MKV", "WEBM")))
    print(" مفاتيح ClearKey: %d" % len(keys))
    print("")
    print(" الملفات في: %s" % outdir)
    print("   yacine_live.m3u     <- الشغال بس (جاهز للمشغّل)")
    print("   yacine_report.txt   <- التقرير + دعم المشغّلات")
    print("   yacine_keys.json    <- مفاتيح فك التشفير")
    print("")
    return rep


def main():
    ap = argparse.ArgumentParser(
        description="Yacine TV stream extractor (Pydroid friendly, stdlib only)")
    ap.add_argument("--out", default=None, help="مجلد المخرجات")
    ap.add_argument("--check", type=int, default=40, help="عدد الفحوصات المتوازية")
    ap.add_argument("--limit", type=int, default=0, help="حد أقصى للقنوات")
    ap.add_argument("--host", default=None, help="هوست API يدوي")
    ap.add_argument("--no-check", action="store_true", help="من غير فحص")
    ap.add_argument("--no-retry", action="store_true", help="من غير إعادة فحص بتوكن جديد")
    ap.add_argument("--watch", type=int, default=0, help="تحديث تلقائي كل N دقيقة")
    ap.add_argument("--serve", type=int, default=0, help="سيرفر محلي على بورت")
    ap.add_argument("--diag", action="store_true", help="تشخيص")
    ap.add_argument("--players", action="store_true", help="تقرير المشغّلات بس")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    outdir = args.out or here

    if args.diag:
        diag(Api(host=args.host))
        return

    if args.players:
        p = None
        for cand in (os.path.join(outdir, "yacine_report.json"),
                     os.path.join(outdir, "final", "yacine_report.json"),
                     os.path.join(here, "yacine_report.json")):
            if os.path.exists(cand):
                p = cand
                break
        if not p:
            print("مفيش تقرير لسه  —  شغّل السكربت مرة الأول.")
            return
        rep = json.load(open(p, encoding="utf-8"))
        print("=" * 56)
        print(" دعم المشغّلات")
        print("=" * 56)
        for k, v in sorted(rep["player_coverage"].items(), key=lambda x: -x[1]):
            print("  %-16s %4d قناة" % (k, v))
        print("")
        print("  ملاحظة: VLC بيحقن الهيدرز بـ EXTHTTP، Kodi بـ")
        print("  inputstream.adaptive، و TiviMate/OTT/Smarters بيدعموا")
        print("  الهيدرز + ClearKey من الإعدادات.")
        return

    if args.serve:
        api = Api(host=args.host)
        api.discover_hosts()
        print("بجيب القنوات ...")
        _, chans, streams = api.crawl(limit=args.limit)
        run_server(args.serve, api, chans, streams)
        return

    if args.watch and args.watch > 0:
        while True:
            try:
                run_once(args, outdir)
            except KeyboardInterrupt:
                print("\nوقفت.")
                return
            except Exception as e:
                print("  !! خطأ: %s" % str(e)[:120])
            print("\n  التحديث الجاي بعد %d دقيقة ... (Ctrl+C للإيقاف)" % args.watch)
            try:
                time.sleep(args.watch * 60)
            except KeyboardInterrupt:
                print("\nوقفت.")
                return
    else:
        run_once(args, outdir)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nاتوقف.")
    except Exception as e:
        print("\n  !! حصل خطأ: %s" % e)
        print("  شغّل:  python yacinetv.py --diag")
