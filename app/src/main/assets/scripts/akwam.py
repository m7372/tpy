#!/usr/bin/env python3
"""
Akwams (akwams.org) - Standalone Local Web Player & Tester
Extracts direct MP4 via Mixdrop/Mxdrop Packer decoder + Plyr + Range-aware proxy.
Run: python3 akwams_web.py
Open: http://127.0.0.1:8091
"""

import html as html_lib
import json
import re
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_URL = "https://akwams.org"
WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HOST = "0.0.0.0"
PORT = 8091
SSL_CTX = ssl.create_default_context()


def http_get(url: str, referer: str = BASE_URL, timeout: int = 25) -> str:
    safe_url = urllib.parse.quote(url, safe=":/?&=%#")
    cmd = [
        "curl", "-sSL", "--compressed", "--http1.1", "--max-time", str(timeout),
        "-A", WEB_UA,
        "-H", "Accept-Language: ar,en;q=0.9",
        "-e", referer,
        safe_url,
    ]
    try:
        out = subprocess.check_output(cmd, timeout=timeout + 3)
        return out.decode("utf-8", errors="ignore")
    except FileNotFoundError:
        req = urllib.request.Request(
            safe_url,
            headers={"User-Agent": WEB_UA, "Referer": referer, "Accept-Language": "ar,en;q=0.9"},
        )
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            return resp.read().decode("utf-8", errors="ignore")


def unpack_js(p: str, a: int, c: int, k: list[str]) -> str:
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def encode_base(n: int, base: int) -> str:
        if n == 0:
            return "0"
        res = []
        while n:
            res.append(alphabet[n % base])
            n //= base
        return "".join(reversed(res))

    mapping = {}
    for i in range(c - 1, -1, -1):
        key = encode_base(i, a) if a <= 36 else str(i)
        if a > 36:
            # standard Dean Edwards base62
            first = "" if i < a else encode_base(i // a, a)
            rem = i % a
            second = chr(rem + 29) if rem > 35 else alphabet[rem]
            key = first + second
        mapping[key] = k[i] if i < len(k) and k[i] else key

    return re.sub(r"\b\w+\b", lambda m: mapping.get(m.group(0), m.group(0)), p)


def parse_categories(raw_html: str, section: str) -> list[dict]:
    cats = []
    seen = set()
    for m in re.finditer(rf"""href=["']({re.escape(BASE_URL)}/category/[^"']+)["'][^>]*>([^<]+)<""", raw_html, re.I):
        u = m.group(1).strip()
        label = html_lib.unescape(m.group(2).strip())
        if not label or u in seen:
            continue
        is_ser = "مسلسلات" in label or "انمي" in label or "رمضان" in label or "/series" in u
        if section == "series" and not is_ser:
            continue
        if section == "movies" and is_ser and "افلام" not in label:
            continue
        seen.add(u)
        cats.append({"url": u, "label": label})
    return cats


def parse_cards(raw_html: str) -> list[dict]:
    items = []
    seen = set()
    blocks = re.split(r"""<div[^>]*class=["'][^"']*entry-box[^"']*["'][^>]*>""", raw_html, flags=re.I)
    for blk in blocks[1:]:
        chunk = blk[:2500]
        am = re.search(rf"""href=["']({re.escape(BASE_URL)}/[^"'#?]+)["']""", chunk, re.I)
        if not am:
            continue
        url = am.group(1).strip()
        if "/category/" in url or "/actor/" in url or url in seen:
            continue
        seen.add(url)
        im = re.search(r"""data-src=["']([^"']+)["']""", chunk, re.I) or re.search(r"""<img[^>]+src=["'](https?://[^"']+)["']""", chunk, re.I)
        poster = im.group(1).strip() if im else ""
        tm = re.search(r"""class=["'][^"']*entry-title[^"']*["'][^>]*>.*?<a[^>]*>([^<]+)<""", chunk, re.I | re.S) or re.search(r"""alt=["']([^"']+)["']""", chunk, re.I)
        title = html_lib.unescape(tm.group(1).strip()) if tm else url.rstrip("/").rsplit("/", 1)[-1]
        is_series = "/series/" in url or "مسلسل" in title
        items.append({"id": url, "title": title, "poster": poster, "type": "series" if is_series else "movie"})
    return items


def get_series_episodes(series_url: str) -> list[dict]:
    raw = http_get(series_url)
    eps = []
    seen = set()
    for m in re.finditer(rf"""href=["']({re.escape(BASE_URL)}/[^"'#?]+)["'][^>]*>(.*?)</a>""", raw, re.I | re.S):
        u = m.group(1).strip()
        if "/series/" in u or "/category/" in u or "/actor/" in u or u in seen:
            continue
        txt = html_lib.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2)).strip())
        if "حلقة" in txt or "الحلقة" in txt or "episode" in u.lower() or "الحلقة" in urllib.parse.unquote(u):
            seen.add(u)
            nm = re.search(r"(\d+)", txt) or re.search(r"(\d+)", urllib.parse.unquote(u))
            ep_num = int(nm.group(1)) if nm else (len(eps) + 1)
            eps.append({"num": ep_num, "title": txt or f"الحلقة {ep_num}", "id": u})
    eps.sort(key=lambda x: x["num"])
    return eps


def extract_mxdrop_mp4(embed_url: str) -> tuple[str, str] | None:
    raw = http_get(embed_url, referer=BASE_URL)
    for sm in re.finditer(r"<script[^>]*>([\s\S]*?)</script>", raw, re.I):
        sc = sm.group(1)
        if "eval(function(p,a,c,k,e,d)" not in sc:
            continue
        pm = re.search(r"return p\}\('((?:\\.|[^'\\])*)'\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*'((?:\\.|[^'\\])*)'\.split\('\|'\)", sc)
        if not pm:
            continue
        p_str = pm.group(1).replace("\\'", "'").replace("\\\\", "\\")
        a = int(pm.group(2))
        c = int(pm.group(3))
        k = pm.group(4).split("|")
        unpacked = unpack_js(p_str, a, c, k)
        wm = re.search(r"""wurl\s*=\s*["']([^"']+)["']""", unpacked)
        if wm:
            u = wm.group(1).strip()
            if u.startswith("//"):
                u = "https:" + u
            return u, "https://mxdrop.click/"
    return None


def resolve_stream(item_url: str) -> dict:
    clean = item_url.rstrip("/")
    watch_url = f"{clean}//watch"
    raw = http_get(watch_url, referer=item_url)
    mix_urls = list(dict.fromkeys(re.findall(r"""["'](https?://(?:mixdrop|mxdrop)\.[^"']+/e/[^"']+)["']""", raw, re.I)))
    if not mix_urls:
        return {"ok": False, "error": "لم يتم العثور على سيرفر Mixdrop"}
    sources = []
    for idx, eu in enumerate(mix_urls[:3]):
        res = extract_mxdrop_mp4(eu)
        if res:
            mp4_url, ref = res
            sources.append({"url": mp4_url, "label": f"سيرفر {idx+1} (MP4)", "referer": ref})
    if not sources:
        return {"ok": False, "error": "تعذر استخراج رابط MP4 من سيرفرات Mixdrop"}
    return {"ok": True, "sources": sources}


HTML_PAGE = r"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Akwams Tester - اكوام</title>
  <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
  <style>
    :root { --bg:#0d1117; --card:#161b22; --accent:#f59e0b; --text:#f0f6fc; --muted:#8b949e; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
    header { position:sticky; top:0; z-index:10; background:#11161d; border-bottom:1px solid #262c36; padding:12px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    .brand { font-weight:800; font-size:18px; color:var(--accent); margin-left:10px; }
    .tabs button, .btn { background:#21262d; color:var(--text); border:1px solid #30363d; padding:8px 14px; border-radius:8px; cursor:pointer; font-size:14px; }
    .tabs button.active, .btn.primary { background:var(--accent); border-color:var(--accent); color:#111; font-weight:700; }
    select, input { background:#0d1117; color:var(--text); border:1px solid #30363d; padding:8px 12px; border-radius:8px; font-size:14px; }
    .search-box { display:flex; gap:6px; flex:1; min-width:220px; }
    .search-box input { flex:1; }
    main { max-width:1280px; margin:0 auto; padding:16px; }
    .player-wrap { background:#000; border-radius:12px; overflow:hidden; margin-bottom:18px; display:none; border:1px solid #262c36; }
    .player-bar { background:var(--card); padding:10px 14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }
    .qualities { display:flex; flex-wrap:wrap; gap:6px; }
    .qualities button { background:#21262d; color:var(--text); border:1px solid #30363d; padding:5px 10px; border-radius:6px; cursor:pointer; font-size:12px; }
    .qualities button.active { background:var(--accent); border-color:var(--accent); color:#111; }
    .series-panel { background:var(--card); padding:12px; border-radius:10px; margin-bottom:16px; display:none; }
    .eps-grid { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
    .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:14px; }
    .card { background:var(--card); border:1px solid #262c36; border-radius:10px; overflow:hidden; cursor:pointer; transition:transform .15s; }
    .card:hover { transform:translateY(-3px); border-color:var(--accent); }
    .card img { width:100%; aspect-ratio:2/3; object-fit:cover; background:#1f242c; display:block; }
    .card .info { padding:8px 10px; font-size:13px; line-height:1.35; }
    .status { color:var(--muted); font-size:13px; margin:8px 0; }
    .pager { display:flex; justify-content:center; gap:10px; margin:20px 0; }
  </style>
</head>
<body>
<header>
  <span class="brand">Akwams Tester</span>
  <div class="tabs">
    <button id="tab-movies" class="active" onclick="switchTab('movies')">أفلام</button>
    <button id="tab-series" onclick="switchTab('series')">مسلسلات</button>
  </div>
  <select id="catSelect" onchange="onCatChange()"><option value="">الكل</option></select>
  <div class="search-box">
    <input id="searchInput" placeholder="ابحث في اكوام..." onkeydown="if(event.key==='Enter') doSearch()" />
    <button class="btn primary" onclick="doSearch()">بحث</button>
  </div>
</header>
<main>
  <div id="playerWrap" class="player-wrap">
    <video id="video" playsinline controls></video>
    <div class="player-bar">
      <strong id="nowPlaying">-</strong>
      <div id="qualities" class="qualities"></div>
    </div>
  </div>
  <div id="seriesPanel" class="series-panel">
    <strong id="seriesTitle"></strong>
    <div id="epsGrid" class="eps-grid"></div>
  </div>
  <div id="status" class="status">جاري التحميل...</div>
  <div id="grid" class="grid"></div>
  <div class="pager">
    <button class="btn" onclick="changePage(-1)">السابق</button>
    <span id="pageLabel" style="align-self:center;">صفحة 1</span>
    <button class="btn" onclick="changePage(1)">التالي</button>
  </div>
</main>
<script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
<script>
let mode = 'movies', page = 1, searchQ = '', catsLoaded = {movies:null, series:null}, plyr = null;

async function loadCategories() {
  if (!catsLoaded[mode]) {
    catsLoaded[mode] = await (await fetch(`/api/categories?type=${mode}`)).json();
  }
  const sel = document.getElementById('catSelect');
  sel.innerHTML = '<option value="">الكل</option>' +
    catsLoaded[mode].map(c => `<option value="${c.url}">${c.label}</option>`).join('');
}

async function loadList() {
  const st = document.getElementById('status');
  st.textContent = 'جاري جلب القائمة...';
  const cat = document.getElementById('catSelect').value;
  const url = searchQ
    ? `/api/search?q=${encodeURIComponent(searchQ)}`
    : `/api/list?type=${mode}&cat=${encodeURIComponent(cat)}&page=${page}`;
  try {
    const resp = await fetch(url);
    const items = await resp.json();
    if (!resp.ok || !Array.isArray(items)) {
      st.textContent = 'خطأ: ' + ((items && items.error) || resp.status);
      return;
    }
    window._items = items;
    document.getElementById('grid').innerHTML = items.map((it, idx) => `
      <div class="card" onclick="openItem(window._items[${idx}])">
        <img src="${it.poster}" loading="lazy" alt="">
        <div class="info">${it.title}</div>
      </div>
    `).join('');
    st.textContent = `تم عرض ${items.length} عنصر`;
    document.getElementById('pageLabel').textContent = searchQ ? 'نتائج البحث' : `صفحة ${page}`;
  } catch (e) {
    st.textContent = 'خطأ: ' + e;
  }
}

function switchTab(m) {
  mode = m; page = 1; searchQ = '';
  document.getElementById('searchInput').value = '';
  document.getElementById('tab-movies').classList.toggle('active', m==='movies');
  document.getElementById('tab-series').classList.toggle('active', m==='series');
  document.getElementById('seriesPanel').style.display = 'none';
  loadCategories().then(loadList);
}
function onCatChange() { page = 1; searchQ = ''; loadList(); }
function doSearch() { searchQ = document.getElementById('searchInput').value.trim(); page = 1; loadList(); }
function changePage(d) { if (searchQ) return; page = Math.max(1, page + d); loadList(); }

async function openItem(it) {
  if (it.type === 'series') {
    document.getElementById('status').textContent = 'جاري جلب الحلقات...';
    const eps = await (await fetch(`/api/episodes?url=${encodeURIComponent(it.id)}`)).json();
    if (eps.length) {
      window._eps = eps;
      document.getElementById('seriesTitle').textContent = it.title;
      document.getElementById('epsGrid').innerHTML = eps.map((ep, idx) =>
        `<button class="btn" onclick="playTarget(window._eps[${idx}].id, '${it.title.replace(/'/g,'')} - ' + window._eps[${idx}].title)">${ep.title}</button>`
      ).join('');
      document.getElementById('seriesPanel').style.display = 'block';
      document.getElementById('status').textContent = `اختر حلقة (${eps.length} حلقة)`;
      window.scrollTo({top:0, behavior:'smooth'});
      return;
    }
  }
  document.getElementById('seriesPanel').style.display = 'none';
  playTarget(it.id, it.title);
}

async function playTarget(targetUrl, label) {
  document.getElementById('status').textContent = 'جاري استخراج رابط MP4 المباشر...';
  const res = await (await fetch(`/api/resolve?url=${encodeURIComponent(targetUrl)}`)).json();
  if (!res.ok || !res.sources || !res.sources.length) {
    document.getElementById('status').textContent = res.error || 'فشل استخراج الرابط';
    return;
  }
  window._sources = res.sources;
  document.getElementById('playerWrap').style.display = 'block';
  document.getElementById('nowPlaying').textContent = label;
  const qDiv = document.getElementById('qualities');
  qDiv.innerHTML = res.sources.map((s, idx) =>
    `<button class="${idx===0?'active':''}" onclick="playSource(window._sources[${idx}], this)">${s.label}</button>`
  ).join('');
  playSource(res.sources[0], qDiv.firstChild);
  document.getElementById('status').textContent = 'جاهز للتشغيل';
  window.scrollTo({top:0, behavior:'smooth'});
}

function playSource(src, btn) {
  document.querySelectorAll('#qualities button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  const video = document.getElementById('video');
  const proxied = `/proxy?url=${encodeURIComponent(src.url)}&ref=${encodeURIComponent(src.referer || '')}`;
  if (!plyr) { plyr = new Plyr(video); }
  video.src = proxied;
  video.play().catch(()=>{});
}

loadCategories().then(loadList);
</script>
</body>
</html>
"""


class AkwamsHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            if parsed.path == "/api/categories":
                sec = "series" if qs.get("type", ["movies"])[0] == "series" else "movies"
                return self._send_json(parse_categories(http_get(f"{BASE_URL}/{sec}"), sec))

            if parsed.path == "/api/list":
                sec = "series" if qs.get("type", ["movies"])[0] == "series" else "movies"
                cat = qs.get("cat", [""])[0].strip()
                page = int(qs.get("page", ["1"])[0] or "1")
                base = cat.rstrip("/") if cat else f"{BASE_URL}/{sec}"
                url = base if page <= 1 else f"{base}/page/{page}/"
                return self._send_json(parse_cards(http_get(url)))

            if parsed.path == "/api/search":
                q = qs.get("q", [""])[0].strip()
                raw = http_get(f"{BASE_URL}/?s={urllib.parse.quote(q)}")
                return self._send_json(parse_cards(raw))

            if parsed.path == "/api/episodes":
                return self._send_json(get_series_episodes(qs.get("url", [""])[0]))

            if parsed.path == "/api/resolve":
                return self._send_json(resolve_stream(qs.get("url", [""])[0]))

            if parsed.path == "/proxy":
                target = qs.get("url", [""])[0]
                ref = qs.get("ref", ["https://mxdrop.click/"])[0] or "https://mxdrop.click/"
                if not target.startswith("http"):
                    self.send_error(400)
                    return
                headers = {"User-Agent": WEB_UA, "Referer": ref}
                if "Range" in self.headers:
                    headers["Range"] = self.headers["Range"]
                req = urllib.request.Request(target, headers=headers)
                with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as resp:
                    self.send_response(resp.status)
                    for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                        v = resp.headers.get(h)
                        if v:
                            self.send_header(h, v)
                    self.end_headers()
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                return
        except urllib.error.HTTPError as e:
            self.send_error(e.code, str(e))
            return
        except Exception as e:
            self._send_json({"error": str(e)}, 500)
            return

        self.send_error(404)


if __name__ == "__main__":
    print(f"Akwams Tester running on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), AkwamsHandler).serve_forever()
