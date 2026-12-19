#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GENRAL TV (com.genraltvpro.app) — سحب كل روابط قنوات البث + الهيدرز + التوكنات + مفاتيح فك التشفير
يعمل على Pydroid 3 بدون أي مكتبات خارجية (stdlib فقط).

الاستخدام:
    python genraltv.py                     # كل القنوات -> m3u + json
    python genraltv.py --list              # اعرض الأسماء بس
    python genraltv.py --cat bein          # فلتر
    python genraltv.py --watch 3600        # تحديث تلقائي كل ساعة
    python genraltv.py --check 20          # اختبر أول 20 رابط
    python genraltv.py --out /sdcard/genral

الملفات الناتجة:
    genral_channels.m3u    -> تشغيل مباشر VLC / MX / Kodi (بالهيدرز)
    genral_channels.json   -> كل البيانات الخام
    genral_headers.json    -> هيدرز كل رابط
    genral_streams.txt     -> رابط + هيدرز في سطر واحد (لسكربتات تانية)
    genral_keys.json       -> مفاتيح/تراخيص فك التشفير (ClearKey / DRM)
"""

import base64
import hashlib
import hmac
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ─────────────────────────────────────────────────────────────
# 1) ثوابت التطبيق (مستخرجة من الـ APK)
# ─────────────────────────────────────────────────────────────

PKG = "com.genraltvpro.app"
APP_NAME = "GENRAL TV"
APP_VERSION = "2.19"
# SHA-1 لشهادة توقيع الـ APK — الباك-إند يتحقق منها جوّه التوكن
CERT_SHA1 = "29CA406BCB43A33B2FECBD228BDDC7A1E11E772D"

API_PATH = "/genral/api/v3"

# مفتاح فك تشفير ردود الـ API (AES-256-CBC، المفتاح = SHA256(النص ده)، الـ IV أول 16 بايت)
AES_PASS = "yNPSFW@;Au,!ir%2"

# صفحة التوجيه اللي فيها هوست الـ API الحالي في <p id="url_v3">
BOOTSTRAP_PAGES = [
    "https://posta13.blogspot.com/p/httpsk8500.html",
    "https://posta13.blogspot.com/p/httpsk8500.html?m=1",
]

# هوست احتياطي لو الصفحة وقعت
FALLBACK_HOSTS = [
    "https://free-fow-fty-fb.find-too-kango-mango.lol",
]

# خدمة ترجّع IP جهازك (الـ CDN بيوقّع التوكن عليه)
IP_ENDPOINT = "https://g1.notnowplz.workers.dev/"

# معرّف الجهاز — أي قيمة ثابتة تنفع، السيرفر بيعيد حساب التوكن بيها
DEFAULT_APP_ID = "a1b2c3d4e5f60718"

# فاصل حساب توكن الـ CDN. التطبيق بيحسب MD5(ip + ":" + key) — مش "|".
# (اتأكدنا من ده من كود sh2.w جوّه الـ APK، وبعد التعديل الروابط بقت ترجّع 200)
STREAM_TOKEN_SEP = ":"

UA_API = "okhttp/3.14.9"
UA_PLAYER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")
# UA نظيفة تُستخدم لو اللي جاية من السيرفر فيها رقم نسخة مكسور (زي 537.3699)
UA_CLEAN = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

TIMEOUT = 30

# ─────────────────────────────────────────────────────────────
# 2) AES-256-CBC نقي بايثون (Pydroid ما فيه cryptography)
# ─────────────────────────────────────────────────────────────

_SBOX = [
    0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
    0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
    0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
    0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
    0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
    0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
    0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
    0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
    0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
    0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
    0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
    0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
    0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
    0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
    0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
    0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i

_RCON = [0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36,0x6c,0xd8,0xab,0x4d]


def _xtime(a):
    a <<= 1
    if a & 0x100:
        a = (a ^ 0x1b) & 0xff
    return a


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= _RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w, nr


def _decrypt_block(block, w, nr):
    s = [[block[r + 4 * c] for c in range(4)] for r in range(4)]

    def ark(rnd):
        for c in range(4):
            for r in range(4):
                s[r][c] ^= w[rnd * 4 + c][r]

    ark(nr)
    for rnd in range(nr - 1, -1, -1):
        for r in range(1, 4):
            s[r] = s[r][-r:] + s[r][:-r]
        for r in range(4):
            for c in range(4):
                s[r][c] = _INV_SBOX[s[r][c]]
        ark(rnd)
        if rnd:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9)
                s[1][c] = _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13)
                s[2][c] = _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11)
                s[3][c] = _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)
    return bytes(s[r][c] for c in range(4) for r in range(4))


def aes_cbc_decrypt(key, iv, data):
    w, nr = _expand_key(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = data[i:i + 16]
        dec = _decrypt_block(blk, w, nr)
        out += bytes(a ^ b for a, b in zip(dec, prev))
        prev = blk
    if out:
        pad = out[-1]
        if 1 <= pad <= 16:
            out = out[:-pad]
    return bytes(out)


def aes_decrypt_payload(b64_text, password=AES_PASS):
    """نفس دالة p02.l جوّه التطبيق: IV = أول 16 بايت، والباقي AES-256-CBC."""
    raw = base64.b64decode(b64_text)
    key = hashlib.sha256(password.encode("utf-8")).digest()
    return aes_cbc_decrypt(key, raw[:16], raw[16:])


# ─────────────────────────────────────────────────────────────
# 3) شبكة + أدوات
# ─────────────────────────────────────────────────────────────

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

# بروكسي اختياري (http/https) — يتم ضبطه من --proxy أو متغير البيئة
_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=_SSL_CTX))


def set_proxy(proxy_url):
    """يضبط بروكسي http(s) لكل الطلبات. مثال: http://127.0.0.1:8080"""
    global _OPENER
    if not proxy_url:
        _OPENER = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=_SSL_CTX))
        return
    if "://" not in proxy_url:
        proxy_url = "http://" + proxy_url
    _OPENER = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}),
        urllib.request.HTTPSHandler(context=_SSL_CTX))


def http_get(url, headers=None, timeout=TIMEOUT, raw=False):
    req = urllib.request.Request(url, headers=headers or {})
    with _OPENER.open(req, timeout=timeout) as r:
        data = r.read()
    return data if raw else data.decode("utf-8", "replace")


def log(*a):
    print(*a, flush=True)


def _ua_sane(ua):
    """يتأكد إن الـ User-Agent نص متصفح سليم — السيرفر بيرجّع نُسخ مقطوعة/تالفة كتير."""
    if not ua or not (20 <= len(ua) <= 300):
        return False
    for bad in ("KHTaML", "aaaa", "Win64; x64; Win64; x64"):
        if bad in ua:
            return False
    # لازم ينتهي بنسخة كاملة (Safari/537.36 أو Firefox/90.0 أو Version/4.0 ...)
    if not re.search(r"(?:Safari|Firefox|Version)/\d+\.\d+[\d.]*\s*$", ua):
        return False
    for name, ver in re.findall(r"(Chrome|Safari|Firefox|Version|AppleWebKit|Gecko)/([\d.]+)", ua):
        parts = [p for p in ver.split(".") if p]
        if not parts or not all(p.isdigit() for p in parts):
            return False
        if any(len(p) > 4 for p in parts):
            return False
        major = int(parts[0])
        if name == "Chrome" and not (40 <= major <= 300):
            return False
        if name == "Firefox" and not (30 <= major <= 300):
            return False
        if name == "Safari" and not (400 <= major <= 900 and len(parts) >= 2 and 10 <= int(parts[1]) <= 99):
            return False
        if name in ("AppleWebKit", "Gecko") and major < 500:
            return False
    return True


def clean_ua(ua):
    if not ua:
        return UA_CLEAN
    ua = " ".join(str(ua).split())
    # مشغّلات مش متصفحات — سليمة كما هي
    if re.fullmatch(r"(?:ExoPlayer|okhttp/[\d.]+|VLC/[\d.]+ LibVLC/[\d.]+|"
                    r"stagefright/[\d.]+|Lavf/[\d.]+|Dalvik/[\d.]+.*)", ua):
        return ua
    if not ua.startswith("Mozilla/5.0 ("):
        return UA_CLEAN
    # تكرار توكن المنصة بيزعّج بعض السيرفرات — نخلّي واحد
    ua = ua.replace("Win64; x64; Win64; x64", "Win64; x64")
    return ua if _ua_sane(ua) else UA_CLEAN


def norm_headers(h):
    out, seen = {}, {}
    for k, v in h.items():
        kl = k.lower()
        if not isinstance(v, str) or not v.strip():
            continue
        if kl in seen:
            if k != kl and seen[kl] == kl:
                out.pop(seen[kl], None)
                out[k] = v
                seen[kl] = k
            continue
        out[k] = v
        seen[kl] = k
    return out


# ─────────────────────────────────────────────────────────────
# 4) العميل
# ─────────────────────────────────────────────────────────────

class GenralTV:
    def __init__(self, app_id=None, host=None, debug=False, ip=None):
        self.app_id = (app_id or DEFAULT_APP_ID).replace(" ", "")
        self.host = (host or "").rstrip("/")
        self.debug = debug
        self._stream_hosts = []
        self._stream_key = ""
        self._ip = (ip or "").strip()
        self._settings = {}

    # ---------- الهوست ----------
    def discover_host(self):
        for page in BOOTSTRAP_PAGES:
            try:
                html = http_get(page, {"User-Agent": UA_PLAYER})
            except Exception as e:
                if self.debug:
                    log("  bootstrap fail:", page, e)
                continue
            m = re.search(r'id=["\']url_v3["\'][^>]*>\s*(https?://[^<\s]+)', html)
            if not m:
                m = re.search(r'url_v3[^>]*>\s*(?:<[^>]+>\s*)*(https?://[^<\s]+)', html)
            host = m.group(1) if m else None
            if not host:
                cands = [c for c in re.findall(
                    r'https://[a-z0-9.\-]+\.(?:lol|sbs|store|xyz|to|site|top|online)/?', html)
                    if not any(x in c for x in ("blogspot", "google", "gstatic", "blogger"))]
                host = cands[0] if cands else None
            if host:
                self.host = host.rstrip("/")
                if self.debug:
                    log("  host from bootstrap:", self.host)
                return self.host
        self.host = FALLBACK_HOSTS[0].rstrip("/")
        return self.host

    def ensure_host(self):
        if not self.host:
            self.discover_host()

    # ---------- التوكن ----------
    def make_token(self, slot=None):
        if slot is None:
            slot = int(time.time() // 300)
        msg = "%s|%s|%s|%s|%d" % (APP_NAME, PKG, APP_VERSION, CERT_SHA1, slot)
        return hmac.new(self.app_id.encode(), msg.encode(), hashlib.sha256).hexdigest().lower()

    def api(self, path, retry=True):
        self.ensure_host()
        url = self.host + API_PATH + urllib.parse.quote(path, safe="/?=&%:")
        headers = {
            "User-Agent": UA_API,
            "x-v3-token": self.make_token(),
            "x-app-id": self.app_id,
            "Accept": "application/json",
        }
        try:
            payload = json.loads(http_get(url, headers))
        except Exception as e:
            if retry:
                if self.debug:
                    log("  api retry:", e)
                self.host = ""
                self.discover_host()
                time.sleep(1)
                return self.api(path, retry=False)
            raise
        if isinstance(payload, dict) and "data" in payload:
            return json.loads(aes_decrypt_payload(payload["data"]))
        return payload

    # ---------- الإعدادات ----------
    def settings(self, force=False):
        if self._settings and not force:
            return self._settings
        try:
            r = self.api("/settings/app.php?v=%s" % APP_VERSION)
            s = r[0] if isinstance(r, list) and r else (r if isinstance(r, dict) else {})
        except Exception as e:
            if self.debug:
                log("  settings fail:", e)
            s = {}
        self._settings = s
        for field in ("stream_hosts", "stream_key"):
            val = s.get(field) or ""
            if not val:
                continue
            try:
                dec = aes_decrypt_payload(val).decode("utf-8", "replace")
            except Exception:
                dec = val
            if field == "stream_hosts":
                self._stream_hosts = [h.strip().rstrip("/") for h in dec.split("|") if h.strip()]
            else:
                self._stream_key = dec.strip()
        return s

    def my_ip(self):
        if self._ip:
            return self._ip
        try:
            self._ip = http_get(IP_ENDPOINT, {"User-Agent": UA_API}).strip()
        except Exception:
            self._ip = ""
        return self._ip

    # ---------- الكتالوج ----------
    def categories(self):
        return self.api("/get/?from=categories")

    def all_channels(self, progress=True):
        cats = self.categories()
        out = []
        for i, c in enumerate(cats, 1):
            try:
                chs = self.api(c["url"])
            except Exception as e:
                if progress:
                    log("  [!] %s: %s" % (c.get("title"), e))
                continue
            for ch in chs:
                ch["_category"] = c.get("title")
                ch["_category_id"] = c.get("id")
                out.append(ch)
            if progress:
                log("  [%d/%d] %-42s %d" % (i, len(cats), str(c.get("title"))[:42], len(chs)))
        return out

    def library(self, kind="movie"):
        return self.api("/get/?from=library&type=%s" % kind)

    def matches(self):
        try:
            return self.api("/matches/")
        except Exception:
            return []

    # ---------- تحويل سيرفر لرابط جاهز ----------
    # مفاتيح تحكّم بترجع من السيرفر ومش هيدرز HTTP حقيقية
    CTRL_KEYS = ("use-token", "use-replace", "use-multi-hosts", "use-referer",
                 "key", "id", "find", "web", "scheme", "position")

    def _server_meta(self, server):
        """يرجّع (headers الحقيقية, المفتاح الخاص بالسيرفر إن وجد, multi)."""
        hdrs = {"User-Agent": clean_ua(server.get("userAgent") or UA_PLAYER)}
        ref = (server.get("Referer") or "").strip()
        if ref:
            hdrs["Referer"] = ref

        obj = {}
        for blob in (server.get("headers"), server.get("otherHeaders")):
            if not blob:
                continue
            if isinstance(blob, dict):
                obj.update(blob)
                continue
            try:
                obj.update(json.loads(blob))
            except Exception:
                # صيغة otherHeaders: "k=v|k=v"
                for part in str(blob).split("|"):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        obj[k.strip()] = v.strip()

        key = ""
        multi = False
        for k, v in obj.items():
            kl = str(k).lower()
            if kl == "key":
                key = str(v).strip()
                continue
            if kl == "use-multi-hosts":
                multi = str(v).lower() == "true"
                continue
            if kl in self.CTRL_KEYS:
                continue
            if isinstance(v, str) and v.strip():
                hdrs[k] = v.strip()

        return norm_headers(hdrs), key, multi

    def stream_token(self, ip=None, key=None):
        """التوكن الحقيقي: MD5(ip + ":" + key) — زي sh2.w جوّه التطبيق بالحرف."""
        ip = ip or self.my_ip()
        key = self._stream_key if key is None else key
        return hashlib.md5(("%s%s%s" % (ip, STREAM_TOKEN_SEP, key)).encode()).hexdigest()

    def resolve_server(self, server, host_index=0):
        raw = "".join((server.get("url") or "").split())
        hdrs, key_override, multi = self._server_meta(server)

        if raw.startswith("stream="):
            path = raw[len("stream="):]
            if not path.startswith("/"):
                path = "/" + path
            self.settings()
            hosts = self._stream_hosts or [h for h in FALLBACK_HOSTS]
            host = hosts[host_index % len(hosts)]
            ip = self.my_ip()
            key = key_override or self._stream_key
            tok = self.stream_token(ip, key)
            url = "%s%s?token=%s&ip=%s" % (host, path, tok, urllib.parse.quote(ip))
            return {
                "url": url,
                "headers": hdrs,
                "type": "stream-signed",
                "note": "token = md5(ip:stream_key)",
                "alt_hosts": hosts,
                "multi": multi,
                "path": path,
                "key": key,
            }

        return {
            "url": raw,
            "headers": hdrs,
            "type": "direct",
            "note": "",
            "alt_hosts": [],
            "multi": multi,
            "path": "",
            "key": key_override,
        }


# ─────────────────────────────────────────────────────────────
# 5) التصدير
# ─────────────────────────────────────────────────────────────

def build_m3u(data):
    """يبني ملف التشغيل من نفس البيانات اللي اتفحصت (عشان الروابط تكون اللي اتأكدنا منها)."""
    lines = ["#EXTM3U"]
    n = 0
    for item in data:
        title = (item.get("title") or "").strip() or ("channel %s" % item.get("id"))
        cat = item.get("category") or ""
        logo = item.get("logo") or ""
        for s in item.get("servers") or []:
            url = s.get("url")
            if not url:
                continue
            if s.get("alive") is False:
                continue
            name = ("%s - %s" % (title, s.get("name") or "")).strip(" -")
            if cat:
                name += " [%s]" % cat
            lines.append('#EXTINF:-1 tvg-name="%s" tvg-logo="%s" group-title="%s",%s'
                         % (title.replace('"', "'"), logo,
                            str(cat).replace('"', "'"), name))
            hdrs = s.get("headers") or {}
            lines.append("#EXTVLCOPT:http-user-agent=%s" % hdrs.get("User-Agent", UA_PLAYER))
            if hdrs.get("Referer"):
                lines.append("#EXTVLCOPT:http-referrer=%s" % hdrs["Referer"])
            lines.append("#EXTHTTP:%s" % json.dumps(hdrs, ensure_ascii=False))
            lic = (s.get("license") or "").strip()
            if lic:
                # ClearKey (kid:key) — Kodi بيقراها من غير أي إعداد
                lines.append("#KODIPROP:inputstream.adaptive.license_type=clearkey")
                lines.append("#KODIPROP:inputstream.adaptive.license_key=%s" % lic)
            lines.append(url)
            n += 1
    return "\n".join(lines) + "\n", n


def build_json(channels, tv):
    out = []
    for ch in channels:
        item = {
            "title": ch.get("title"),
            "category": ch.get("_category"),
            "id": ch.get("id"),
            "key": ch.get("key"),
            "logo": ch.get("logo"),
            "servers": [],
        }
        try:
            servers = json.loads(ch.get("servers") or "[]")
        except Exception:
            servers = []
        for s in servers:
            r = tv.resolve_server(s)
            item["servers"].append({
                "name": s.get("name"),
                "type": r["type"],
                "url": r["url"],
                "headers": r["headers"],
                "license": s.get("license") or "",
                "raw_url": s.get("url"),
                "alt_hosts": r.get("alt_hosts", []),
            })
        out.append(item)
    return out


def probe_stream(url, headers, timeout=12):
    """بيجرّب الرابط فعليًا ويرجّع (ok, code, note)."""
    h = dict(headers or {})
    h["Range"] = "bytes=0-2048"
    try:
        req = urllib.request.Request(url, headers=h)
        with _OPENER.open(req, timeout=timeout) as r:
            code = r.status
            body = r.read(2048)
    except urllib.error.HTTPError as e:
        return False, e.code, "http %s" % e.code
    except Exception as e:
        return False, 0, str(e)[:50]
    if code in (200, 206):
        if b"#EXTM3U" in body or b"<MPD" in body or b"ftyp" in body[:64]:
            return True, code, "playlist"
        if body:
            return True, code, "bytes"
    return False, code, "unexpected"


def check_urls(data, limit=20, tv=None, fix_hosts=True):
    """يختبر الروابط؛ ولو الهوست وقع يجرّب باقي هوستات الـ CDN ويستبدله."""
    ok = bad = 0
    seen = 0
    for item in data:
        if seen >= limit:
            break
        for s in item["servers"]:
            if seen >= limit:
                break
            if not s.get("url"):
                continue
            seen += 1
            good, code, note = probe_stream(s["url"], s["headers"])
            # لو فشل: جرّب الهوستات البديلة بنفس المسار والتوكن
            if not good and fix_hosts and s.get("path") and tv is not None:
                alts = [h for h in (s.get("alt_hosts") or []) if h not in s["url"]]
                for alt in alts[:4]:
                    cand = "%s%s?token=%s&ip=%s" % (
                        alt, s["path"], tv.stream_token(None, s.get("key")),
                        urllib.parse.quote(tv.my_ip()))
                    g2, c2, n2 = probe_stream(cand, s["headers"])
                    if g2:
                        s["url"] = cand
                        good, code, note = True, c2, "alt-host"
                        break
            s["alive"] = bool(good)
            if good:
                ok += 1
                log("  %-3s OK   %-44s %s" % (code, str(item.get("title"))[:44], note))
            else:
                bad += 1
                log("  %-3s FAIL %-44s %s" % (code, str(item.get("title"))[:44], note))
    log("[check] ok=%d fail=%d" % (ok, bad))
    return ok, bad



# ─────────────────────────────────────────────────────────────
# 6b) وضع السيرفر المحلي — البلاي‌ليست تتحدّث لوحدها بالـ IP الحالي
# ─────────────────────────────────────────────────────────────

def serve(port, tv, cat_filter=None):
    """سيرفر صغير على الموبايل: كل ما المشغّل يطلب /list.m3u يعيد توقيع التوكن بالـ IP الحالي.

    فايدة: مش محتاج تعيد تشغيل السكربت كل ما شبكة الموبايل تغيّر الـ IP.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    log("[*] تحميل الكتالوج مرة واحدة ...")
    tv.ensure_host()
    tv.settings()
    chans = tv.all_channels()
    if cat_filter:
        q = cat_filter.lower()
        chans = [c for c in chans
                 if q in str(c.get("title", "")).lower()
                 or q in str(c.get("_category", "")).lower()]
    log("[*] %d قناة جاهزة" % len(chans))
    log("[*] شغّل المشغّل على: http://127.0.0.1:%d/list.m3u" % port)

    def fresh_m3u():
        tv._ip = ""          # نجيب الـ IP الحالي كل مرة
        data = build_json(chans, tv)
        m3u, n = build_m3u(data)
        return m3u, n

    class H(BaseHTTPRequestHandler):
        def _send(self, body, ctype):
            raw = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            p = self.path.split("?")[0]
            try:
                if p in ("/list.m3u", "/list.m3u8", "/", "/playlist.m3u"):
                    m3u, n = fresh_m3u()
                    log("  [m3u] %d entries → %s" % (n, tv.my_ip()))
                    self._send(m3u, "audio/x-mpegurl; charset=utf-8")
                elif p == "/list.json":
                    tv._ip = ""
                    data = build_json(chans, tv)
                    self._send(json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")
                else:
                    self.send_error(404)
            except Exception as e:
                log("  [!] %s" % e)
                self.send_error(500)

        def log_message(self, *a):
            pass

    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()

# ─────────────────────────────────────────────────────────────
# 6) main
# ─────────────────────────────────────────────────────────────

def run_once(args):
    tv = GenralTV(app_id=args.app_id, host=args.host, debug=args.debug, ip=args.ip)
    log("[*] discovering API host ...")
    tv.ensure_host()
    log("[*] host: %s" % tv.host)
    log("[*] loading settings (stream hosts / key) ...")
    tv.settings()
    if tv._stream_hosts:
        log("[*] stream hosts: %d" % len(tv._stream_hosts))
    log("[*] fetching categories & channels ...")
    chans = tv.all_channels()
    log("[*] total channels: %d" % len(chans))

    if args.cat:
        q = args.cat.lower()
        chans = [c for c in chans
                 if q in str(c.get("title", "")).lower()
                 or q in str(c.get("_category", "")).lower()]
        log("[*] filtered: %d" % len(chans))

    if args.list:
        for c in chans:
            print("%-45s | %s" % (str(c.get("title"))[:45], c.get("_category")))
        return

    os.makedirs(args.out, exist_ok=True)

    # 1) نحوّل كل السيرفرات لروابط جاهزة الأول
    data = build_json(chans, tv)
    for item in data:
        for s in item["servers"]:
            s["alive"] = True

    # 2) نختبر قبل ما نكتب أي ملف — واللي واقع نجرب له هوست تاني
    if args.check:
        log("[*] checking %d urls ..." % args.check)
        check_urls(data, args.check, tv=tv)
        if args.alive_only:
            for item in data:
                item["servers"] = [s for s in item["servers"] if s.get("alive")]
            data = [i for i in data if i["servers"]]
            log("[*] alive only: %d channels / %d links"
                % (len(data), sum(len(i["servers"]) for i in data)))

    p_json = os.path.join(args.out, "genral_channels.json")
    json.dump(data, open(p_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log("[+] %s  (%d channels)" % (p_json, len(data)))

    m3u, n = build_m3u(data)
    p_m3u = os.path.join(args.out, "genral_channels.m3u")
    open(p_m3u, "w", encoding="utf-8").write(m3u)
    log("[+] %s  (%d entries)" % (p_m3u, n))

    hdr = {}
    lines = []
    keys = {}
    for item in data:
        for s in item["servers"]:
            if not s["url"]:
                continue
            hdr[s["url"]] = s["headers"]
            lines.append("%s\t%s" % (s["url"], json.dumps(s["headers"], ensure_ascii=False)))
            if s["license"]:
                keys[s["url"]] = s["license"]
    json.dump(hdr, open(os.path.join(args.out, "genral_headers.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    open(os.path.join(args.out, "genral_streams.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump(keys, open(os.path.join(args.out, "genral_keys.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log("[+] headers: %d urls | keys/license: %d" % (len(hdr), len(keys)))

    log("[✓] done — %s" % time.strftime("%Y-%m-%d %H:%M:%S"))


def main():
    import argparse
    p = argparse.ArgumentParser(description="GENRAL TV channel/stream extractor")
    p.add_argument("--host", help="API host (يتحدد تلقائيًا لو مش موجود)")
    p.add_argument("--app-id", default=DEFAULT_APP_ID, help="device id")
    p.add_argument("--ip", default="", help="ثبّت الـ IP يدوي (لو الـ IP endpoint فشل)")
    p.add_argument("--proxy", default="", help="بروكسي http(s) مثال: http://127.0.0.1:8080")
    p.add_argument("--cat", help="فلتر باسم القسم أو القناة")
    p.add_argument("--out", default="genral_out", help="مجلد الحفظ")
    p.add_argument("--list", action="store_true", help="اعرض القنوات بس")
    p.add_argument("--check", type=int, default=0, help="اختبر أول N رابط")
    p.add_argument("--alive-only", action="store_true", help="احفظ الروابط الشغالة بس")
    p.add_argument("--watch", type=int, default=0, help="حدّث كل N ثانية")
    p.add_argument("--serve", type=int, default=0, help="سيرفر محلي على بورت (مثال 8088)")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()

    if args.proxy:
        set_proxy(args.proxy)

    if args.serve:
        tv = GenralTV(app_id=args.app_id, host=args.host, debug=args.debug, ip=args.ip)
        serve(args.serve, tv, args.cat)
        return

    if args.watch:
        while True:
            try:
                run_once(args)
            except Exception as e:
                log("[!] %s" % e)
            log("[~] next update in %ds" % args.watch)
            time.sleep(args.watch)
    else:
        run_once(args)


if __name__ == "__main__":
    main()
