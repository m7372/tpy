#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=====================================================================
 SuperSnap TV  —  supersnap.py  v1.0
 أداة سحب روابط البث (قنوات + أفلام + مسلسلات) من سيرفرات التطبيق
 (Xtream Codes API) مع الهيدرز والتوكنات، فحص الشغال فقط،
 مفاتيح فك التشفير، تحديث تلقائي، وسيرفر محلي يحقن الهيدرز.

 Python 3 · stdlib فقط · AES-128/192/256 (CBC/ECB) مكتوب جوّاها
 يشتغل على Pydroid 3 على طول بدون pip install
=====================================================================
"""

import argparse
import base64
import binascii
import concurrent.futures as cf
import gzip
import hashlib
import io
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0"
UA_APP = "SuperSnap/1.0"
UA_BROWSER = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36")
VIP_CONFIG_URL = "https://raw.githubusercontent.com/tvalabody/sanad/refs/heads/main/VIP.json"

# سيرفرات التطبيق (مستخرجة من VIP.json المدمج في الحزمة) — قابلة للتحديث تلقائياً
BUILTIN_SERVERS = [
    "http://amlive.cc:80",
    "http://dana4kpro.com:8080",
    "http://fun26.xyz",
    "http://showplustv.info:80",
    "http://iqli.online",
    "http://baqiramlive.site",
    "http://km-in.org",
    "http://golden-pro-it.com:8080",
    "http://freezone657.site:2052",
    "http://marveliptv.life:80",
    "http://myhand.org:8080",
]

WORKDIR = os.path.dirname(os.path.abspath(__file__))
SERVERS_CACHE = os.path.join(WORKDIR, "supersnap_servers.json")
STATE_FILE = os.path.join(WORKDIR, "supersnap_state.json")
SESSION_FILE = os.path.join(WORKDIR, "supersnap_session.json")
EXTRA_SERVERS = os.path.join(WORKDIR, "supersnap_extra_servers.json")

PRINT_LOCK = threading.Lock()


def log(msg=""):
    with PRINT_LOCK:
        try:
            print(msg, flush=True)
        except Exception:
            pass


# =====================================================================
#  1) AES  (AES-128 / 192 / 256  ·  ECB + CBC  ·  PKCS7)
# =====================================================================

_SBOX = bytes((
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
))

_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i


def _xtime(a):
    a <<= 1
    if a & 0x100:
        a ^= 0x11B
    return a & 0xFF


_MUL = {}


def _mul(a, b):
    if a == 0 or b == 0:
        return 0
    key = (a, b)
    v = _MUL.get(key)
    if v is not None:
        return v
    r = 0
    x, y = a, b
    while y:
        if y & 1:
            r ^= x
        x = _xtime(x)
        y >>= 1
    _MUL[key] = r & 0xFF
    return r & 0xFF


class AES(object):
    """AES block cipher (128/192/256) — pure python."""

    __slots__ = ("nk", "nr", "rk")

    def __init__(self, key):
        key = bytes(key)
        if len(key) not in (16, 24, 32):
            raise ValueError("AES key must be 16/24/32 bytes")
        self.nk = len(key) // 4
        self.nr = self.nk + 6
        rk = [None] * (4 * (self.nr + 1))
        for i in range(self.nk):
            rk[i] = list(key[4 * i:4 * i + 4])
        rcon = 1
        for i in range(self.nk, 4 * (self.nr + 1)):
            t = list(rk[i - 1])
            if i % self.nk == 0:
                t = t[1:] + t[:1]
                t = [_SBOX[x] for x in t]
                t[0] ^= rcon
                rcon = _xtime(rcon)
            elif self.nk > 6 and i % self.nk == 4:
                t = [_SBOX[x] for x in t]
            prev = rk[i - self.nk]
            rk[i] = [prev[j] ^ t[j] for j in range(4)]
        self.rk = rk

    def encrypt_block(self, block):
        rk, nr = self.rk, self.nr
        s = list(block)
        for c in range(4):
            col = rk[c]
            for r in range(4):
                s[4 * c + r] ^= col[r]
        for rnd in range(1, nr + 1):
            t = [0] * 16
            for c in range(4):
                k = 4 * c
                t[k + 0] = _SBOX[s[4 * ((c + 0) % 4) + 0]]
                t[k + 1] = _SBOX[s[4 * ((c + 1) % 4) + 1]]
                t[k + 2] = _SBOX[s[4 * ((c + 2) % 4) + 2]]
                t[k + 3] = _SBOX[s[4 * ((c + 3) % 4) + 3]]
            s = t
            if rnd != nr:
                for c in range(4):
                    k = 4 * c
                    a0, a1, a2, a3 = s[k], s[k + 1], s[k + 2], s[k + 3]
                    s[k + 0] = _mul(a0, 2) ^ _mul(a1, 3) ^ a2 ^ a3
                    s[k + 1] = a0 ^ _mul(a1, 2) ^ _mul(a2, 3) ^ a3
                    s[k + 2] = a0 ^ a1 ^ _mul(a2, 2) ^ _mul(a3, 3)
                    s[k + 3] = _mul(a0, 3) ^ a1 ^ a2 ^ _mul(a3, 2)
            base = 4 * rnd
            for c in range(4):
                col = rk[base + c]
                for r in range(4):
                    s[4 * c + r] ^= col[r]
        return bytes(s)

    def decrypt_block(self, block):
        rk, nr = self.rk, self.nr
        s = list(block)
        for c in range(4):
            col = rk[4 * nr + c]
            for r in range(4):
                s[4 * c + r] ^= col[r]
        for rnd in range(nr - 1, -1, -1):
            t = [0] * 16
            for c in range(4):
                k = 4 * c
                t[4 * ((c + 0) % 4) + 0] = _INV_SBOX[s[k + 0]]
                t[4 * ((c + 1) % 4) + 1] = _INV_SBOX[s[k + 1]]
                t[4 * ((c + 2) % 4) + 2] = _INV_SBOX[s[k + 2]]
                t[4 * ((c + 3) % 4) + 3] = _INV_SBOX[s[k + 3]]
            s = t
            base = 4 * rnd
            for c in range(4):
                col = rk[base + c]
                for r in range(4):
                    s[4 * c + r] ^= col[r]
            if rnd != 0:
                for c in range(4):
                    k = 4 * c
                    a0, a1, a2, a3 = s[k], s[k + 1], s[k + 2], s[k + 3]
                    s[k + 0] = _mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9)
                    s[k + 1] = _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13)
                    s[k + 2] = _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11)
                    s[k + 3] = _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)
        return bytes(s)


def pkcs7_pad(data, blk=16):
    n = blk - (len(data) % blk)
    return data + bytes([n]) * n


def pkcs7_unpad(data, blk=16):
    if not data or len(data) % blk:
        return data
    n = data[-1]
    if 1 <= n <= blk and data[-n:] == bytes([n]) * n:
        return data[:-n]
    return data


def aes_cbc_encrypt(key, iv, data, pad=True):
    data = pkcs7_pad(data) if pad else data
    if len(data) % 16:
        raise ValueError("data length must be a multiple of 16")
    a = AES(key)
    out = bytearray()
    prev = bytes(iv)
    for i in range(0, len(data), 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = a.encrypt_block(blk)
        out += prev
    return bytes(out)


def aes_cbc_decrypt(key, iv, data, unpad=True):
    if len(data) < 16:
        return b""
    data = data[:len(data) - (len(data) % 16)]
    a = AES(key)
    out = bytearray()
    prev = bytes(iv)
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        dec = a.decrypt_block(blk)
        out += bytes(x ^ y for x, y in zip(dec, prev))
        prev = blk
    res = bytes(out)
    return pkcs7_unpad(res) if unpad else res


def aes_ecb_decrypt(key, data, unpad=True):
    if len(data) < 16:
        return b""
    data = data[:len(data) - (len(data) % 16)]
    a = AES(key)
    res = b"".join(a.decrypt_block(data[i:i + 16]) for i in range(0, len(data), 16))
    return pkcs7_unpad(res) if unpad else res


def aes_ecb_encrypt(key, data, pad=True):
    data = pkcs7_pad(data) if pad else data
    a = AES(key)
    return b"".join(a.encrypt_block(data[i:i + 16]) for i in range(0, len(data), 16))


# =====================================================================
#  2) فك تشفير الردود (JSON / gzip / zlib / base64 / AES)
# =====================================================================

class PayloadError(Exception):
    pass


def key_material(k):
    """يحوّل مفتاح مكتوب (hex أو نص) إلى bytes بطول صحيح."""
    if isinstance(k, bytes):
        raw = k
    else:
        s = str(k).strip()
        if re.fullmatch(r"(?:0x)?[0-9a-fA-F]{32}", s):
            raw = bytes.fromhex(s[2:] if s.lower().startswith("0x") else s)
        elif re.fullmatch(r"(?:0x)?[0-9a-fA-F]{48}", s):
            raw = bytes.fromhex(s[2:] if s.lower().startswith("0x") else s)
        elif re.fullmatch(r"(?:0x)?[0-9a-fA-F]{64}", s):
            raw = bytes.fromhex(s[2:] if s.lower().startswith("0x") else s)
        else:
            raw = s.encode("utf-8", "ignore")
    if len(raw) in (16, 24, 32):
        return raw
    return hashlib.sha256(raw).digest()


def _b64_any(b):
    s = b.strip()
    s = re.sub(rb"\s+", b"", s)
    s += b"=" * (-len(s) % 4)
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return dec(s)
        except (binascii.Error, ValueError):
            continue
    return None


def try_json(b):
    t = b.strip()
    if t[:1] in (b"{", b"[", b'"'):
        try:
            return json.loads(t.decode("utf-8", "ignore"))
        except Exception:
            return None
    return None


def inflate_any(b):
    for wbits in (15, 47, -15, 31):
        try:
            return zlib.decompress(b, wbits)
        except Exception:
            pass
    try:
        return gzip.decompress(b)
    except Exception:
        pass
    return None


def decode_payload(raw, keys=None, depth=0):
    """
    يفك أي شكل رد: JSON مباشر · gzip/zlib · base64 · AES-CBC/ECB
    keys: قائمة مفاتيح AES تجرّب بالترتيب.
    يرجع (object, method)
    """
    if depth > 4 or raw is None:
        raise PayloadError("payload")
    if not isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw)
    raw = bytes(raw)

    obj = try_json(raw)
    if obj is not None:
        return obj, "json"

    inf = inflate_any(raw)
    if inf:
        try:
            return decode_payload(inf, keys, depth + 1)
        except PayloadError:
            pass

    if raw[:1] not in (b"{", b"["):
        dec = _b64_any(raw)
        if dec:
            obj = try_json(dec)
            if obj is not None:
                return obj, "base64+json"
            try:
                return decode_payload(dec, keys, depth + 1)
            except PayloadError:
                pass

    for k in (keys or []):
        try:
            key = key_material(k)
        except Exception:
            continue
        cands = []
        if len(raw) >= 32:
            cands.append((raw[:16], raw[16:], "aes-cbc(iv=first16)"))
        for guess_iv in (b"\x00" * 16, key[:16]):
            cands.append((guess_iv, raw, "aes-cbc(iv=%s)" % guess_iv.hex()[:8]))
        for iv, ct, tag in cands:
            try:
                pt = aes_cbc_decrypt(key, iv, ct)
            except Exception:
                continue
            if not pt:
                continue
            try:
                return decode_payload(pt, keys, depth + 1)
            except PayloadError:
                continue
        try:
            pt = aes_ecb_decrypt(key, raw)
            if pt:
                try:
                    return decode_payload(pt, keys, depth + 1)
                except PayloadError:
                    pass
        except Exception:
            pass

    raise PayloadError("تعذّر فك الرد (%d بايت)" % len(raw))


# =====================================================================
#  3) HTTP
# =====================================================================

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def fetch(url, headers=None, timeout=10, limit=400000, byte_range=None):
    """GET لا يرفع استثناء. يرجع (status, headers_dict, body_bytes)."""
    h = {
        "User-Agent": UA_APP,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "keep-alive",
    }
    if headers:
        for k, v in headers.items():
            if v:
                h[k] = v
    if byte_range:
        h["Range"] = "bytes=%s" % byte_range
    req = urllib.request.Request(url, headers=h)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX)
        code = getattr(resp, "status", None) or resp.getcode()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        body = resp.read(limit) if limit else b""
        resp.close()
    except urllib.error.HTTPError as e:
        code = e.code
        try:
            hdrs = {k.lower(): v for k, v in e.headers.items()}
        except Exception:
            hdrs = {}
        try:
            body = e.read(limit or 0)
        except Exception:
            body = b""
        try:
            e.close()
        except Exception:
            pass
    except Exception as e:
        return 0, {}, (str(e).encode("utf-8", "ignore"))
    enc = (hdrs.get("content-encoding") or "").lower()
    if body and "gzip" in enc:
        inf = inflate_any(body)
        if inf:
            body = inf
    return code, hdrs, body


# =====================================================================
#  4) سيرفرات التطبيق + التحديث التلقائي
# =====================================================================

def parse_servers(text):
    out = []
    for m in re.finditer(r'"url"\s*:\s*"([^"]+)"', text or ""):
        u = m.group(1).strip().rstrip("/")
        if u.startswith("http") and u not in out:
            out.append(u)
    return out


def load_servers(refresh=False, verbose=True):
    cached = []
    age = None
    try:
        with open(SERVERS_CACHE, "r", encoding="utf-8") as f:
            data = json.load(f)
        cached = [u for u in data.get("servers", []) if u]
        age = time.time() - float(data.get("ts", 0))
    except Exception:
        pass

    need = refresh or not cached or (age is not None and age > 6 * 3600)
    if need:
        code, _, body = fetch(VIP_CONFIG_URL, timeout=10, limit=200000)
        if code == 200:
            live = parse_servers(body.decode("utf-8", "ignore"))
            if live:
                cached = live
                try:
                    with open(SERVERS_CACHE, "w", encoding="utf-8") as f:
                        json.dump({"ts": time.time(), "servers": live}, f, ensure_ascii=False, indent=1)
                except Exception:
                    pass
                if verbose:
                    log("[*] تحديث قائمة السيرفرات من الإعدادات البعيدة: %d سيرفر" % len(live))
    if not cached:
        cached = list(BUILTIN_SERVERS)

    # سيرفرات يضيفها المستخدم بنفسه (نفس صيغة {"servers": ["http://..."]})
    try:
        with open(EXTRA_SERVERS, "r", encoding="utf-8") as f:
            extra = json.load(f)
        lst = extra.get("servers") if isinstance(extra, dict) else extra
        for u in (lst or []):
            u = str(u).strip().rstrip("/")
            if u.startswith("http") and u not in cached:
                cached.append(u)
                if verbose:
                    log("[*] سيرفر مضاف من عندك: %s" % u)
    except Exception:
        pass
    return cached


def probe_servers(servers, timeout=8):
    """يفحص مين سيرفر رد فعلاً (player_api.php موجود)."""
    res = []

    def one(s):
        code, hdrs, body = fetch(s.rstrip("/") + "/player_api.php", timeout=timeout, limit=2048)
        return s, code, body[:160]

    with cf.ThreadPoolExecutor(max_workers=min(12, max(1, len(servers)))) as ex:
        for s, code, body in ex.map(one, servers):
            alive = code in (200, 401, 403, 451, 429) or (200 <= code < 500 and code != 404)
            res.append({"server": s, "code": code, "alive": alive, "body": body.decode("utf-8", "ignore")})
    res.sort(key=lambda r: (not r["alive"], r["code"]))
    return res


# =====================================================================
#  5) تسجيل الدخول + الـ API
# =====================================================================

class Session(object):
    def __init__(self, server, user, password, keys=None):
        self.server = server.rstrip("/")
        self.user = user
        self.password = password
        self.keys = keys or []
        self.user_info = {}
        self.server_info = {}

    def api(self, action=None, extra=None, timeout=15):
        q = {"username": self.user, "password": self.password}
        if action:
            q["action"] = action
        if extra:
            q.update(extra)
        url = self.server + "/player_api.php?" + urllib.parse.urlencode(q)
        code, hdrs, body = fetch(url, timeout=timeout, limit=6 * 1024 * 1024)
        if code != 200:
            return None, code
        try:
            obj, _ = decode_payload(body, self.keys)
        except PayloadError:
            return None, code
        return obj, code

    def check(self, timeout=10):
        obj, code = self.api(None, timeout=timeout)
        if not isinstance(obj, dict):
            return False, code
        ui = obj.get("user_info") or {}
        self.user_info = ui
        self.server_info = obj.get("server_info") or {}
        auth = ui.get("auth")
        if isinstance(auth, str):
            auth = auth.strip()
        ok = str(auth) in ("1", "True", "true")
        return ok, code


def login(servers, user, password, keys=None, timeout=10):
    """يجرب كل السيرفرات ويرجع Session شغالة أو None."""
    preferred = None
    try:
        with open(SESSION_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)
        if s.get("user") == user:
            preferred = s.get("server")
    except Exception:
        pass

    order = list(servers)
    if preferred and preferred in order:
        order.remove(preferred)
        order.insert(0, preferred)

    for srv in order:
        sess = Session(srv, user, password, keys)
        try:
            ok, code = sess.check(timeout=timeout)
        except Exception:
            ok, code = False, 0
        if ok:
            try:
                with open(SESSION_FILE, "w", encoding="utf-8") as f:
                    json.dump({"server": srv, "user": user, "ts": time.time()}, f)
            except Exception:
                pass
            return sess
        log("    - %-34s HTTP %s  (مش شغال/مرفوض)" % (srv, code))
    return None


# =====================================================================
#  6) بناء الروابط
# =====================================================================

def q(s):
    return urllib.parse.quote(str(s), safe="")


def build_url(host, user, pw, kind, sid, ext):
    base = host.rstrip("/")
    if kind == "live":
        path = "live"
    elif kind == "movie":
        path = "movie"
    else:
        path = "series"
    return "%s/%s/%s/%s/%s.%s" % (base, path, q(user), q(pw), sid, ext)


def item(cid, name, kind, url, group="", logo="", ext="ts", extra=None):
    d = {
        "id": str(cid),
        "name": name or "",
        "type": kind,
        "group": group or "",
        "logo": logo or "",
        "url": url,
        "ext": ext,
    }
    if extra:
        d.update(extra)
    return d


def collect_live(sess, live_ext="ts"):
    cats = sess.api("get_live_categories")[0] or []
    catmap = {str(c.get("category_id")): c.get("category_name", "") for c in cats if isinstance(c, dict)}
    streams = sess.api("get_live_streams")[0] or []
    out = []
    for st in streams:
        if not isinstance(st, dict):
            continue
        sid = st.get("stream_id")
        if sid is None:
            continue
        ext = st.get("container_extension") or live_ext
        url = build_url(sess.server, sess.user, sess.password, "live", sid, ext)
        out.append(item(sid, st.get("name"), "live", url,
                        catmap.get(str(st.get("category_id")), "Live"),
                        st.get("stream_icon", ""), ext,
                        {"epg": st.get("epg_channel_id", ""), "num": st.get("num", 0)}))
    return out


def collect_vod(sess):
    cats = sess.api("get_vod_categories")[0] or []
    catmap = {str(c.get("category_id")): c.get("category_name", "") for c in cats if isinstance(c, dict)}
    streams = sess.api("get_vod_streams")[0] or []
    out = []
    for st in streams:
        if not isinstance(st, dict):
            continue
        sid = st.get("stream_id")
        if sid is None:
            continue
        ext = st.get("container_extension") or "mp4"
        url = build_url(sess.server, sess.user, sess.password, "movie", sid, ext)
        out.append(item(sid, st.get("name"), "movie", url,
                        catmap.get(str(st.get("category_id")), "Movies"),
                        st.get("stream_icon", ""), ext))
    return out


def collect_series(sess, max_series=None, workers=8):
    cats = sess.api("get_series_categories")[0] or []
    catmap = {str(c.get("category_id")): c.get("category_name", "") for c in cats if isinstance(c, dict)}
    series = sess.api("get_series")[0] or []
    out = []
    if max_series:
        series = series[:max_series]

    def one(se):
        sid = se.get("series_id")
        if sid is None:
            return []
        obj = sess.api("get_series_info", {"series_id": sid})[0]
        if not isinstance(obj, dict):
            return []
        eps = obj.get("episodes") or {}
        res = []
        if isinstance(eps, dict):
            for season, lst in eps.items():
                for ep in (lst or []):
                    eid = ep.get("id")
                    if eid is None:
                        continue
                    ext = ep.get("container_extension") or "mp4"
                    url = build_url(sess.server, sess.user, sess.password, "series", eid, ext)
                    title = ep.get("title") or ("S%sE%s" % (season, ep.get("episode_num", "")))
                    res.append(item(eid, "%s — %s" % (se.get("name", ""), title), "series", url,
                                    catmap.get(str(se.get("category_id")), "Series"),
                                    se.get("cover", ""), ext,
                                    {"series_id": sid, "season": season}))
        return res

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(one, [s for s in series if isinstance(s, dict)]):
            out.extend(part)
    return out


def collect_m3u_dump(sess):
    """طريقة سريعة: get.php يرجّع كل القائمة مرة واحدة."""
    url = "%s/get.php?%s" % (sess.server, urllib.parse.urlencode(
        {"username": sess.user, "password": sess.password, "type": "m3u_plus", "output": "ts"}))
    code, hdrs, body = fetch(url, timeout=60, limit=80 * 1024 * 1024)
    if code != 200 or b"#EXTM3U" not in body[:4096]:
        return []
    text = body.decode("utf-8", "ignore")
    out = []
    cur = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            cur = {"extinf": line}
            m = re.search(r'tvg-name="([^"]*)"', line)
            cur["name"] = m.group(1) if m else line.rsplit(",", 1)[-1].strip()
            m = re.search(r'group-title="([^"]*)"', line)
            cur["group"] = m.group(1) if m else ""
            m = re.search(r'tvg-logo="([^"]*)"', line)
            cur["logo"] = m.group(1) if m else ""
        elif line and not line.startswith("#"):
            u = line
            kind = "live"
            if "/movie/" in u:
                kind = "movie"
            elif "/series/" in u:
                kind = "series"
            ext = u.rsplit(".", 1)[-1].split("?")[0] if "." in u else "ts"
            sid = u.rstrip("/").rsplit("/", 1)[-1].split(".")[0]
            out.append(item(sid, cur.get("name", ""), kind, u, cur.get("group", ""),
                            cur.get("logo", ""), ext))
            cur = {}
    return out


# =====================================================================
#  7) الهيدرز + الفحص (حقن هيدرز)
# =====================================================================

def header_profiles(url, channel_headers=None):
    """ترتيب محاولات الهيدرز: هيدرز القناة → التطبيق → متصفح → بدون."""
    host = urllib.parse.urlsplit(url).netloc
    origin = "%s://%s" % (urllib.parse.urlsplit(url).scheme or "http", host)
    profs = []
    if channel_headers:
        profs.append(dict(channel_headers))
    profs.append({"User-Agent": UA_APP})
    profs.append({
        "User-Agent": UA_BROWSER,
        "Referer": origin + "/",
        "Origin": origin,
        "Accept-Language": "ar,en;q=0.8",
    })
    profs.append({
        "User-Agent": UA_APP,
        "Referer": origin + "/",
        "X-Requested-With": "com.app.supersnap",
    })
    profs.append({})
    seen = []
    for p in profs:
        if p not in seen:
            seen.append(p)
    return seen


def parse_extm3u(text):
    """يرجع (عدد السيجمنتس, first_variant_url, key_info_list)."""
    segs = 0
    first_var = None
    keys = []
    base_lines = text.splitlines()
    for line in base_lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("#EXT-X-KEY") or s.startswith("#EXT-X-SESSION-KEY"):
            info = {}
            for k, v in re.findall(r'([A-Z0-9\-]+)=("[^"]*"|[^,]*)', s.split(":", 1)[-1]):
                info[k] = v.strip('"')
            if info.get("METHOD", "NONE") != "NONE":
                keys.append(info)
        elif s.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r'URI="([^"]+)"', s)
            if m and not first_var:
                first_var = m.group(1)
        elif not s.startswith("#"):
            segs += 1
            if not first_var:
                first_var = s
    return segs, first_var, keys


def _try_alts(res, alts, timeout, deep):
    """لو الرابط فشل بامتداد معيّن، جرّب البديل (ts ↔ m3u8)."""
    for a in (alts or []):
        if a and a != res.get("url"):
            r = probe_one(a, timeout=timeout, deep=deep, alts=None)
            if r.get("status") == "ok":
                r["note"] = (r.get("note", "") + " (alt-ext)")
                r["alt_url"] = a
                return r
    return res


def probe_one(url, timeout=8, deep=True, channel_headers=None, alts=None):
    """
    يفحص رابط: يرجع dict فيه status/headers/code/note
    status: ok | blocked | dead | error
    """
    profiles = header_profiles(url, channel_headers)
    cat = None
    for idx, hdrs in enumerate(profiles):
        code, rh, body = fetch(url, headers=hdrs, timeout=timeout, limit=64 * 1024, byte_range="0-16383")
        if code in (200, 206):
            cat = (code, hdrs, body, idx)
            break
        if code in (401, 403, 451, 429, 467):
            cat = (code, hdrs, body, idx)
            continue
        if code in (404, 410):
            return _try_alts({"status": "dead", "code": code, "headers": dict(hdrs), "note": "", "seg": 0},
                             alts, timeout, deep)
        if cat is None:
            cat = (code, hdrs, body, idx)

    if cat is None:
        return {"status": "error", "code": 0, "headers": {}, "note": "no-response", "seg": 0}

    code, hdrs, body, idx = cat
    if code not in (200, 206):
        return _try_alts({"status": "blocked", "code": code, "headers": dict(hdrs),
                          "note": "http-%s" % code, "seg": 0}, alts, timeout, deep)

    head = body[:1200].lstrip()
    is_m3u = head.startswith(b"#EXTM3U") or b"#EXT-X-" in head
    if not is_m3u:
        # ممكن يكون سيجمنت أو ملف مباشر
        return {"status": "ok", "code": code, "headers": dict(hdrs), "note": "direct", "seg": 1}

    segs, first, keys = parse_extm3u(body.decode("utf-8", "ignore"))
    if not deep:
        return {"status": "ok", "code": code, "headers": dict(hdrs), "note": "m3u8",
                "seg": segs, "keys": keys}

    if first:
        u2 = urllib.parse.urljoin(url, first)
        if u2 != url:
            c2, h2, b2 = fetch(u2, headers=hdrs, timeout=timeout, limit=4096, byte_range="0-4095")
            if c2 in (200, 206):
                return {"status": "ok", "code": code, "headers": dict(hdrs),
                        "note": "manifest+segment", "seg": segs, "keys": keys}
            if c2 in (401, 403, 451, 467):
                return {"status": "blocked", "code": c2, "headers": dict(hdrs),
                        "note": "seg-%s" % c2, "seg": segs, "keys": keys}
            return {"status": "error", "code": c2, "headers": dict(hdrs),
                    "note": "seg-%s" % c2, "seg": segs, "keys": keys}
    return {"status": "ok" if segs else "error", "code": code, "headers": dict(hdrs),
            "note": "manifest-only", "seg": segs, "keys": keys}


# =====================================================================
#  8) مفاتيح فك التشفير (#EXT-X-KEY / ClearKey)
# =====================================================================

def extract_keys(results, timeout=8):
    """يحمّل مفاتيح AES-128 من URI ويجمع ClearKey."""
    out = {}
    pending = []
    for r in results:
        for kv in (r.get("keys") or []):
            method = (kv.get("METHOD") or "").upper()
            uri = kv.get("URI")
            iv = kv.get("IV", "")
            if uri and uri.startswith("http"):
                pending.append((uri, method, iv, r.get("url")))
            elif uri:
                pending.append((urllib.parse.urljoin(r.get("url", ""), uri), method, iv, r.get("url")))
            if "license_key" in (kv.get("URI") or ""):
                out[kv.get("URI")] = {"type": "clearkey", "raw": kv.get("URI")}

    def one(t):
        uri, method, iv, src = t
        code, hdrs, body = fetch(uri, timeout=timeout, limit=64)
        kid = hashlib.md5(uri.encode()).hexdigest()[:16]
        rec = {"kid": kid, "method": method, "uri": uri, "iv": iv, "example": src}
        if code in (200, 206) and body:
            rec["key"] = body[:32].hex()
            rec["key_len"] = len(body[:32])
        else:
            rec["error"] = code
        return kid, rec

    if pending:
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            for kid, rec in ex.map(one, pending[:400]):
                out[kid] = rec
    return out


# =====================================================================
#  9) الإخراج
# =====================================================================

def hdr_opts(headers):
    """سطور الهيدرز لملف m3u."""
    lines = []
    ua = (headers or {}).get("User-Agent") or (headers or {}).get("user-agent")
    if ua:
        lines.append("#EXTVLCOPT:http-user-agent=%s" % ua)
    extra = {k: v for k, v in (headers or {}).items()
             if k.lower() in ("referer", "origin", "cookie", "authorization", "x-requested-with")}
    if extra:
        lines.append("#EXTHTTP:%s" % json.dumps(extra, ensure_ascii=False))
    return lines


def write_m3u(path, items, title="SuperSnap"):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("#EXTM3U\n")
        for it in items:
            name = (it.get("name") or "channel").replace("\n", " ").strip()
            f.write('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="%s" group-title="%s",%s\n'
                    % (it.get("id", ""), name, it.get("logo", ""), it.get("group", ""), name))
            for ln in hdr_opts(it.get("headers")):
                f.write(ln + "\n")
            f.write(it["url"] + "\n")


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    try:
        save_json(STATE_FILE, st)
    except Exception:
        pass


PLAYER_TABLE = [
    ("Kodi (19+/21)", "HLS", "DASH", "نعم", "نعم", "الأفضل مع #KODIPROP + #EXTVLCOPT"),
    ("TiviMate", "HLS", "DASH", "نعم", "نعم", "مع Python محلي للهيدرز"),
    ("OTT Navigator", "HLS", "DASH", "نعم", "نعم", "يدعم الهيدرز والمفاتيح"),
    ("VLC (موبايل)", "HLS", "-", "نعم", "-", "يشغّل HLS بالهيدرز، DASH لأ"),
    ("IPTV Smarters", "HLS", "جزئي", "نعم", "جزئي", "أفضل مع m3u"),
    ("MX Player", "HLS", "-", "لا", "-", "مش بيقرا الهيدرز → استخدم --serve"),
]


def print_players():
    log("")
    log("دعم المشغّلات (اللي بيطلع من الروابط النهاردة):")
    log("%-16s %-6s %-6s %-8s %-10s %s" % ("المشغّل", "HLS", "DASH", "هيدرز", "ClearKey", "ملاحظة"))
    for row in PLAYER_TABLE:
        log("%-16s %-6s %-6s %-8s %-10s %s" % row)


# =====================================================================
#  10) السيرفر المحلي (حقن الهيدرز + إعادة توقيع)
# =====================================================================

class ProxyState(object):
    def __init__(self):
        self.items = []
        self.session = None
        self.lock = threading.Lock()
        self.profiles = {}


def make_proxy(st, port):
    class H(BaseHTTPRequestHandler):
        server_version = "SuperSnapProxy/" + VERSION

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="text/plain; charset=utf-8", extra=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass

        def _prefix(self):
            host = self.headers.get("Host") or ("127.0.0.1:%d" % port)
            return "http://%s" % host

        def _mk(self, url, pid):
            return "%s/p?u=%s&h=%d" % (self._prefix(),
                                       base64.urlsafe_b64encode(url.encode()).decode().rstrip("="), pid)

        def do_GET(self):
            p = urllib.parse.urlsplit(self.path)
            if p.path in ("/", "/list.m3u", "/live.m3u", "/all.m3u", "/vod.m3u"):
                which = p.path.strip("/").replace(".m3u", "") or "live"
                with st.lock:
                    its = list(st.items)
                if which == "vod":
                    its = [i for i in its if i["type"] != "live"]
                elif which in ("live", ""):
                    its = [i for i in its if i["type"] == "live"]
                out = ["#EXTM3U"]
                for i, it in enumerate(its):
                    name = (it.get("name") or "ch").replace("\n", " ")
                    out.append('#EXTINF:-1 tvg-id="%s" tvg-logo="%s" group-title="%s",%s'
                               % (it.get("id", ""), it.get("logo", ""), it.get("group", ""), name))
                    pid = i % 8
                    st.profiles[pid] = it.get("headers") or {}
                    out.append(self._mk(it["url"], pid))
                self._send(200, "\n".join(out) + "\n", "application/vnd.apple.mpegurl")
                return

            if p.path == "/p":
                qs = urllib.parse.parse_qs(p.query)
                try:
                    url = base64.urlsafe_b64decode(qs.get("u", [""])[0] + "===").decode("utf-8", "ignore")
                except Exception:
                    self._send(400, "bad url")
                    return
                pid = int(qs.get("h", ["0"])[0] or 0)
                hdrs = st.profiles.get(pid) or {}
                code, rh, body = fetch(url, headers=hdrs, timeout=20, limit=8 * 1024 * 1024)
                ctype = rh.get("content-type", "application/octet-stream")
                if b"#EXTM3U" in body[:2048] or "mpegurl" in ctype.lower():
                    txt = body.decode("utf-8", "ignore")
                    lines = []
                    for ln in txt.splitlines():
                        s = ln.strip()
                        if not s:
                            continue
                        if s.startswith("#"):
                            lines.append(re.sub(r'URI="([^"]+)"',
                                                lambda m: 'URI="%s"' % self._mk(
                                                    urllib.parse.urljoin(url, m.group(1)), pid), s))
                        else:
                            lines.append(self._mk(urllib.parse.urljoin(url, s), pid))
                    self._send(code if code else 200, "\n".join(lines) + "\n",
                               "application/vnd.apple.mpegurl")
                    return
                self._send(code if code else 200, body, ctype)
                return

            self._send(404, "not found")

    httpd = ThreadingHTTPServer(("0.0.0.0", port), H)
    log("[*] السيرفر المحلي شغّال:  http://<IP-الموبايل>:%d/list.m3u" % port)
    log("    في VLC/TiviMate افتح العنوان ده — الهيدرز بتتحقن تلقائياً.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("\n[*] قفلت السيرفر.")


# =====================================================================
#  11) التشغيل
# =====================================================================

def diag(servers, user=None, password=None, keys=None):
    log("[1/2] فحص سيرفرات التطبيق (%d) ..." % len(servers))
    res = probe_servers(servers)
    for r in res:
        log("    %-34s HTTP %-4s %s" % (r["server"], r["code"], "شغال" if r["alive"] else "مقفول"))
    alive = [r["server"] for r in res if r["alive"]]
    log("    المجموع الشغّال: %d/%d" % (len(alive), len(servers)))
    if user and password:
        log("[2/2] تجربة تسجيل الدخول ...")
        s = login(alive or servers, user, password, keys)
        if s:
            ui = s.user_info
            log("    تمام — السيرفر: %s" % s.server)
            log("    الحساب: %s | الحالة: %s | ينتهي: %s"
                % (ui.get("username"), ui.get("status"), ui.get("exp_date")))
        else:
            log("    فشل الدخول على كل السيرفرات (يوزر/باس غلط أو منتهي).")
    return alive


def main():
    ap = argparse.ArgumentParser(
        prog="supersnap.py",
        description="SuperSnap TV — سحب روابط البث + هيدرز + مفاتيح + فحص الشغال فقط")
    ap.add_argument("-u", "--user", help="اسم المستخدم (Xtream)")
    ap.add_argument("-p", "--pass", dest="password", help="الباسورد")
    ap.add_argument("--code", help="user:pass مرة واحدة")
    ap.add_argument("--types", default="live,vod,series", help="live,vod,series (افتراضي: الكل)")
    ap.add_argument("--live-ext", default="ts", help="ts أو m3u8 (افتراضي ts)")
    ap.add_argument("--threads", type=int, default=48, help="عدد الثريدات للفحص")
    ap.add_argument("--timeout", type=float, default=8, help="مهلة كل طلب بالثواني")
    ap.add_argument("--limit", type=int, default=0, help="حد أقصى لعدد الروابط المفحوصة")
    ap.add_argument("--no-check", action="store_true", help="بدون فحص (سحب سريع)")
    ap.add_argument("--deep", action="store_true", default=True, help="فحص عميق (مانيفست + أول سيجمنت)")
    ap.add_argument("--aes-key", action="append", default=[], help="مفتاح AES (hex أو نص) — يتكرر")
    ap.add_argument("--no-aes-auto", action="store_true", help="ما تشتقش مفاتيح AES من بيانات الحساب")
    ap.add_argument("--fresh", action="store_true", help="يتجاهل نتايج الفحص القديمة ويبدأ من الأول")
    ap.add_argument("--refresh-servers", action="store_true", help="تحديث قائمة السيرفرات من الإعدادات البعيدة")
    ap.add_argument("--list-servers", action="store_true", help="عرض السيرفرات فقط")
    ap.add_argument("--diag", action="store_true", help="تشخيص السيرفرات والدخول")
    ap.add_argument("--serve", type=int, nargs="?", const=8088, help="سيرفر محلي يحقن الهيدرز (بورت)")
    ap.add_argument("--watch", type=int, default=0, help="تحديث تلقائي كل N دقيقة")
    ap.add_argument("--m3u-dump", action="store_true", help="طريقة get.php السريعة (كل القائمة مرة واحدة)")
    ap.add_argument("--outdir", default=WORKDIR, help="مجلد المخرجات")
    args = ap.parse_args()

    if args.code and ":" in args.code:
        a, b = args.code.split(":", 1)
        args.user, args.password = a.strip(), b.strip()

    log("=" * 70)
    log(" SuperSnap TV — supersnap.py v%s   (AES-128/256 مدمج · stdlib فقط)" % VERSION)
    log("=" * 70)

    servers = load_servers(refresh=args.refresh_servers)

    if args.list_servers:
        for i, s in enumerate(servers, 1):
            log("%2d. %s" % (i, s))
        return

    if args.diag:
        diag(servers, args.user, args.password, args.aes_key)
        return

    if not args.user or not args.password:
        log("محتاج بيانات الحساب (نفس اللي بتدخله في التطبيق).")
        try:
            args.user = args.user or input("اسم المستخدم: ").strip()
            args.password = args.password or input("الباسورد: ").strip()
        except EOFError:
            log("! مفيش يوزر/باس — استخدم -u و -p")
            return

    # مفاتيح AES: اللي بتديه + مفاتيح مشتقة من بيانات الحساب (لوحات كتير بتشفّر بيها)
    aes_keys = list(args.aes_key)
    if not args.no_aes_auto:
        u_, p_ = args.user or "", args.password or ""
        for cand in (u_ + p_, p_ + u_, p_, u_,
                     hashlib.md5((u_ + p_).encode()).hexdigest(),
                     hashlib.md5(p_.encode()).hexdigest(),
                     hashlib.sha256((u_ + p_).encode()).hexdigest()):
            if cand and cand not in aes_keys:
                aes_keys.append(cand)
    args.aes_key = aes_keys

    if args.fresh:
        try:
            os.remove(STATE_FILE)
        except OSError:
            pass

    outdir = args.outdir
    os.makedirs(outdir, exist_ok=True)
    kinds = [k.strip() for k in args.types.split(",") if k.strip()]

    def run_once():
        log("[1/5] تسجيل الدخول على سيرفرات التطبيق ...")
        sess = login(servers, args.user, args.password, args.aes_key, timeout=args.timeout)
        if not sess:
            log("! فشل الدخول. جرّب --diag أو راجع اليوزر/الباس.")
            return None
        ui = sess.user_info or {}
        log("    تمام: %s | حالة: %s | ينتهي: %s"
            % (sess.server, ui.get("status"), ui.get("exp_date")))

        allitems = []
        if args.m3u_dump:
            log("[2/5] get.php (سحب كل القائمة مرة واحدة) ...")
            allitems = collect_m3u_dump(sess)
            log("    %d عنصر" % len(allitems))

        if not allitems:
            if "live" in kinds:
                log("[2/5] قنوات البث ...")
                live = collect_live(sess, args.live_ext)
                log("    %d قناة" % len(live))
                allitems += live
            if "vod" in kinds:
                log("[3/5] أفلام ...")
                vod = collect_vod(sess)
                log("    %d فيلم" % len(vod))
                allitems += vod
            if "series" in kinds:
                log("[4/5] مسلسلات ...")
                ser = collect_series(sess)
                log("    %d حلقة" % len(ser))
                allitems += ser

        allitems = [i for i in allitems if i.get("url")]
        if args.limit:
            allitems = allitems[:args.limit]
        log("    المجموع: %d رابط" % len(allitems))

        st = load_state()
        state = st.setdefault("checked", {}) if isinstance(st, dict) else {}

        if args.no_check:
            log("[5/5] بدون فحص (زي ما طلبت).")
            for it in allitems:
                it["headers"] = {"User-Agent": UA_APP}
            ok = allitems
            blocked = dead = err = 0
        else:
            todo = [i for i in allitems if i["url"] not in state]
            log("[5/5] فحص %d رابط (باقي %d مفحوص قبل كده) ..." % (len(todo), len(allitems) - len(todo)))
            done = [0]
            lock = threading.Lock()

            def work(it):
                alts = []
                if it["type"] == "live":
                    base = it["url"]
                    if base.lower().endswith(".ts"):
                        alts = [base[:-3] + ".m3u8"]
                    elif base.lower().endswith(".m3u8"):
                        alts = [base[:-5] + ".ts"]
                r = probe_one(it["url"], timeout=args.timeout, deep=args.deep, alts=alts)
                r["url"] = it["url"]
                if r.get("alt_url"):
                    it["url"] = r["alt_url"]
                    it["ext"] = it["url"].rsplit(".", 1)[-1]
                with lock:
                    state[it["url"]] = {"s": r["status"], "c": r["code"], "h": r["headers"],
                                        "n": r["note"], "k": r.get("keys", [])}
                    done[0] += 1
                    if done[0] % 50 == 0:
                        log("    ... %d/%d" % (done[0], len(todo)))
                return it, r

            ok = []
            blocked = dead = err = 0
            with cf.ThreadPoolExecutor(max_workers=max(4, args.threads)) as ex:
                for it, r in ex.map(work, todo):
                    it["headers"] = r["headers"]
                    if r["status"] == "ok":
                        ok.append(it)
                    elif r["status"] == "blocked":
                        blocked += 1
                    elif r["status"] == "dead":
                        dead += 1
                    else:
                        err += 1
            # اللي كان مفحوص قبل كده
            have = {i["url"] for i in ok}
            for it in allitems:
                if it["url"] in state and it["url"] not in have:
                    c = state[it["url"]]
                    if c.get("s") == "ok":
                        it["headers"] = c.get("h") or {"User-Agent": UA_APP}
                        ok.append(it)
                        have.add(it["url"])
            save_state(st)

        # المخرجات
        live_ok = [i for i in ok if i["type"] == "live"]
        vod_ok = [i for i in ok if i["type"] != "live"]
        write_m3u(os.path.join(outdir, "supersnap_live.m3u"), live_ok, "SuperSnap Live")
        write_m3u(os.path.join(outdir, "supersnap_vod.m3u"), vod_ok, "SuperSnap VOD")
        write_m3u(os.path.join(outdir, "supersnap_all.m3u"), ok, "SuperSnap All")
        save_json(os.path.join(outdir, "supersnap_channels.json"), ok)
        save_json(os.path.join(outdir, "supersnap_headers.json"),
                  {i["url"]: i.get("headers") for i in ok})

        keys = {}
        for it in ok:
            for kv in (state.get(it["url"], {}).get("k") or []):
                kv = dict(kv)
                kv["url"] = it["url"]
                keys[hashlib.md5(json.dumps(kv, sort_keys=True).encode()).hexdigest()[:16]] = kv
        if keys:
            save_json(os.path.join(outdir, "supersnap_keys.json"), keys)

        report = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "server": sess.server,
            "user": args.user,
            "total": len(allitems),
            "ok": len(ok),
            "live_ok": len(live_ok),
            "vod_ok": len(vod_ok),
            "blocked": blocked,
            "dead": dead,
            "error": err,
            "keys": len(keys),
            "ua": UA_APP,
        }
        save_json(os.path.join(outdir, "supersnap_report.json"), report)
        with open(os.path.join(outdir, "supersnap_report.txt"), "w", encoding="utf-8") as f:
            f.write("SuperSnap TV — تقرير\n")
            for k, v in report.items():
                f.write("%-10s: %s\n" % (k, v))

        log("")
        log("خلصت ✔")
        log("  روابط كلها        : %d" % len(allitems))
        log("  شغّالة ومتأكد منها: %d  (قنوات %d · أفلام/مسلسلات %d)" % (len(ok), len(live_ok), len(vod_ok)))
        log("  محجوبة/403        : %d" % blocked)
        log("  ميتة/404          : %d" % dead)
        log("  أخطاء             : %d" % err)
        log("  مفاتيح تشفير     : %d" % len(keys))
        log("  الملفات في       : %s" % outdir)
        print_players()
        return ok

    result = run_once()

    if args.serve and result is not None:
        st = ProxyState()
        st.items = result
        make_proxy(st, args.serve)
        return

    if args.watch and args.watch > 0:
        log("")
        log("[*] تحديث تلقائي كل %d دقيقة — سيبه شغّال (Ctrl+C للخروج)" % args.watch)
        while True:
            time.sleep(max(60, args.watch * 60))
            log("")
            log("=== تحديث %s ===" % time.strftime("%H:%M:%S"))
            try:
                run_once()
            except Exception as e:
                log("! خطأ في التحديث: %s" % e)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("\n[*] خروج.")
        sys.exit(0)
