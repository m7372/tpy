#!/usr/bin/env python3
"""
MySeed (m.myseed.tv) - Standalone Local Web Player & Tester
Replicates MySeedRepository.kt logic with CookieJar + Plyr + hls.js + Range-aware proxy.
Run: python3 myseed_web.py
Open: http://127.0.0.1:8090
"""

import html as html_lib
import json
import os
import re
import ssl
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_URL = "https://m.myseed.tv"
GATEWAY_REFERER = "https://d.myseed.tv/"
WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HOST = "0.0.0.0"
PORT = 8090

SSL_CTX = ssl.create_default_context()

MOVIE_CATEGORIES = [
    {"slug": "arabic-movies/", "label": "أفلام عربية"},
    {"slug": "foreign-movies/", "label": "أفلام أجنبية"},
    {"slug": "turkish-movies/", "label": "أفلام تركية"},
    {"slug": "indian-movies/", "label": "أفلام هندية"},
    {"slug": "asian-movies/", "label": "أفلام آسيوية"},
    {"slug": "netflix/netflix-movies/", "label": "أفلام نتفليكس"},
    {"slug": "animation-movies/", "label": "أفلام أنيميشن"},
    {"slug": "dubbed-movies/", "label": "أفلام مدبلجة"},
    {"slug": "افلام-كلاسيكيه/", "label": "أفلام كلاسيكية"},
    {"slug": "مسرحيات-عربي/", "label": "مسرحيات عربية"},
]

SERIES_CATEGORIES = [
    {"slug": "arabic-series/", "label": "مسلسلات عربية"},
    {"slug": "foreign-series/", "label": "مسلسلات أجنبية"},
    {"slug": "turkish-series/", "label": "مسلسلات تركية"},
    {"slug": "مسلسلات-مصريه/", "label": "مسلسلات مصرية"},
    {"slug": "مسلسلات-كوريه/", "label": "مسلسلات كورية"},
    {"slug": "مسلسلات-هندية/", "label": "مسلسلات هندية"},
    {"slug": "netflix/netflix-series/", "label": "مسلسلات نتفليكس"},
    {"slug": "cartoon-series/", "label": "مسلسلات كرتون"},
    {"slug": "dubbed-series/", "label": "مسلسلات مدبلجة"},
    {"slug": "مسلسلات-رمضان/ramadan-series-2026/", "label": "رمضان 2026"},
    {"slug": "مسلسلات-رمضان/ramadan-series-2025/", "label": "رمضان 2025"},
    {"slug": "مسلسلات-رمضان/ramadan-series-2024/", "label": "رمضان 2024"},
    {"slug": "مسلسلات-رمضان/ramadan-series-2023/", "label": "رمضان 2023"},
    {"slug": "برامج-تلفزيونية/", "label": "برامج تلفزيونية"},
    {"slug": "wwe-shows/", "label": "مصارعة"},
]


def http_get(url: str, referer: str = BASE_URL, timeout: int = 30, cookie_file: str | None = None) -> str:
    safe_url = urllib.parse.quote(url, safe=":/?&=%#")
    cmd = [
        "curl", "-sSL", "--compressed", "--http1.1", "--max-time", str(timeout),
        "-A", WEB_UA,
        "-H", "Accept-Language: ar,en;q=0.9",
        "-e", referer,
    ]
    if cookie_file:
        cmd.extend(["-c", cookie_file, "-b", cookie_file])
    cmd.append(safe_url)
    last_err = None
    for _ in range(2):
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
        except Exception as e:
            last_err = e
    raise last_err


def parse_catalog_cards(raw_html: str, is_series: bool) -> list[dict]:
    if not raw_html:
        return []
    card_rx = re.compile(
        rf"""<a[^>]+href=["']({re.escape(BASE_URL)}/[^"'<>]+/)["'][^>]*title=["']([^"']+)["'][^>]*class=["'][^"']*movie__block[^"']*["'][^>]*>(.*?)</a>""",
        re.IGNORECASE | re.DOTALL,
    )
    data_src_rx = re.compile(r"""data-src=["']([^"']+)["']""", re.IGNORECASE)
    src_rx = re.compile(r"""src=["'](https?://[^"']+)["']""", re.IGNORECASE)
    year_rx = re.compile(r"""\b(19\d{2}|20\d{2})\b""")

    seen = set()
    items = []
    for m in card_rx.finditer(raw_html):
        url = m.group(1).strip()
        if "/category/" in url or "/find/" in url or url in seen:
            continue
        seen.add(url)
        title = html_lib.unescape(m.group(2).strip())
        inner = m.group(3)
        pm = data_src_rx.search(inner) or src_rx.search(inner)
        poster = pm.group(1).strip() if pm else ""
        ym = year_rx.search(title)
        items.append({
            "id": url,
            "title": title,
            "poster": poster,
            "year": ym.group(1) if ym else "",
            "type": "series" if is_series else "movie",
        })
    return items


def load_list(is_series: bool, cat_slug: str, page: int) -> list[dict]:
    slug = cat_slug.strip().lstrip("/")
    if not slug:
        cats = (
            ["arabic-series/", "foreign-series/", "turkish-series/", "مسلسلات-كوريه/", "مسلسلات-رمضان/ramadan-series-2026/"]
            if is_series
            else ["arabic-movies/", "foreign-movies/", "turkish-movies/", "indian-movies/", "asian-movies/"]
        )
        def fetch_one(s: str) -> list[dict]:
            u = f"{BASE_URL}/category/{s}" if page <= 1 else f"{BASE_URL}/category/{s}page/{page}/"
            try:
                return parse_catalog_cards(http_get(u), is_series)
            except Exception:
                return []
        with ThreadPoolExecutor(max_workers=5) as ex:
            chunks = list(ex.map(fetch_one, cats))
        merged, seen = [], set()
        max_len = max((len(c) for c in chunks), default=0)
        for i in range(max_len):
            for c in chunks:
                if i < len(c) and c[i]["id"] not in seen:
                    seen.add(c[i]["id"])
                    merged.append(c[i])
        return merged

    if not slug.endswith("/"):
        slug += "/"
    u = f"{BASE_URL}/category/{slug}" if page <= 1 else f"{BASE_URL}/category/{slug}page/{page}/"
    return parse_catalog_cards(http_get(u), is_series)


def extract_meta(raw_html: str, prop: str) -> str:
    rx = re.compile(
        rf"""<meta[^>]+(?:property|name)=["']{re.escape(prop)}["'][^>]+content=["']([^"']+)["']""",
        re.IGNORECASE,
    )
    m = rx.search(raw_html)
    return html_lib.unescape(m.group(1).strip()) if m else ""


def get_series_detail(url: str) -> dict:
    clean = url.rstrip("/")
    raw = http_get(f"{clean}/")
    plot = extract_meta(raw, "og:description") or "لا يوجد وصف متاح"
    thumb = extract_meta(raw, "og:image")
    title = extract_meta(raw, "og:title")

    m_prefix = re.search(rf"{re.escape(BASE_URL)}/(.+?)-s\d+-eps\d+", f"{clean}/", re.I)
    slug_prefix = m_prefix.group(1) if m_prefix else None

    def parse_eps(season_html: str) -> list[dict]:
        seen = set()
        eps = []
        cont = re.search(r"episodes__list[^>]*>(.*?)</ul>", season_html, re.I | re.S)
        if cont:
            for m in re.finditer(rf"""<a[^>]+href=["']({re.escape(BASE_URL)}/[^"'<>]+)["'][^>]*>(.*?)</a>""", cont.group(1), re.I | re.S):
                ep_url = m.group(1).strip().rstrip("/")
                if ep_url.endswith("/watch") or ep_url.endswith("/download") or ep_url in seen:
                    continue
                seen.add(ep_url)
                inner = m.group(2)
                nm = re.search(r"epi__num[^>]*>.*?(\d+)", inner, re.I | re.S) or re.search(r"(?:eps|episode|الحلقة)-?(\d+)", ep_url, re.I)
                ep_num = int(nm.group(1)) if nm else (len(eps) + 1)
                eps.append({"num": ep_num, "title": f"الحلقة {ep_num}", "id": f"{ep_url}/watch/"})
        if not eps:
            for m in re.finditer(rf"""<a[^>]+href=["']({re.escape(BASE_URL)}/[^"'<>]+eps\d+/?)["'][^>]*>""", season_html, re.I):
                ep_url = m.group(1).strip().rstrip("/")
                if ep_url.endswith("/watch") or ep_url.endswith("/download") or ep_url in seen:
                    continue
                if slug_prefix and slug_prefix.lower() not in ep_url.lower():
                    continue
                seen.add(ep_url)
                nm = re.search(r"eps(\d+)", ep_url, re.I)
                ep_num = int(nm.group(1)) if nm else (len(eps) + 1)
                eps.append({"num": ep_num, "title": f"الحلقة {ep_num}", "id": f"{ep_url}/watch/"})
        eps.sort(key=lambda x: x["num"])
        return eps

    season_urls = list(dict.fromkeys(re.findall(rf"""data-url=["']({re.escape(BASE_URL)}/selary/[^"']+)["']""", raw, re.I)))
    seasons = {}
    if len(season_urls) > 1:
        with ThreadPoolExecutor(max_workers=4) as ex:
            fetched = list(ex.map(lambda u: (u, http_get(u)), season_urls))
        for idx, (_, s_html) in enumerate(fetched, 1):
            eps = parse_eps(s_html)
            if eps:
                seasons[str(idx)] = eps
    if not seasons:
        eps = parse_eps(raw)
        seasons["1"] = eps if eps else [{"num": 1, "title": "الحلقة 1", "id": f"{clean}/watch/"}]

    return {"title": title, "plot": plot, "poster": thumb, "seasons": seasons}


def resolve_stream(watch_or_post_url: str) -> dict:
    clean = watch_or_post_url.strip().rstrip("/")
    watch_url = f"{clean}/" if clean.endswith("/watch") else f"{clean}/watch/"
    fd, cfile = tempfile.mkstemp(prefix="ms_c_", suffix=".txt")
    os.close(fd)
    try:
        watch_html = http_get(watch_url, cookie_file=cfile)
        vm = re.search(r"(/vids\.php\?t=[a-f0-9]+)", watch_html, re.I)
        if not vm:
            return {"ok": False, "error": "لم يتم العثور على vids.php"}
        vids_html = http_get(f"{BASE_URL}{vm.group(1)}", referer=watch_url, cookie_file=cfile)
        gm = re.search(r"""(https://d\.myseed\.tv/player-gateway\.php[^"'<> ]+)""", vids_html, re.I)
        if not gm:
            return {"ok": False, "error": "لم يتم العثور على player-gateway"}
        gateway_url = gm.group(1).replace("&amp;", "&")
        gateway_html = http_get(gateway_url, referer=f"{BASE_URL}/", cookie_file=cfile)
        sm = re.search(r"""<source[^>]+src=["']([^"']+)["']""", gateway_html, re.I) or re.search(
            r"""(https?://[^\s"'<>]+\.(?:mp4|m3u8)[^\s"'<>]*)""", gateway_html, re.I
        )
        if not sm:
            return {"ok": False, "error": "لم يتم العثور على رابط الفيديو داخل المشغل"}
        stream_url = sm.group(1).strip()
        is_hls = ".m3u8" in stream_url.lower()
        return {
            "ok": True,
            "url": stream_url,
            "type": "hls" if is_hls else "mp4",
            "referer": GATEWAY_REFERER,
        }
    finally:
        try:
            os.remove(cfile)
        except OSError:
            pass


HTML_PAGE = r"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>MySeed Tester - ماي سيد</title>
  <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
  <style>
    :root { --bg:#0d1117; --card:#161b22; --accent:#10b981; --text:#f0f6fc; --muted:#8b949e; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
    header { position:sticky; top:0; z-index:10; background:#11161d; border-bottom:1px solid #262c36; padding:12px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    .brand { font-weight:800; font-size:18px; color:var(--accent); margin-left:10px; }
    .tabs button, .btn { background:#21262d; color:var(--text); border:1px solid #30363d; padding:8px 14px; border-radius:8px; cursor:pointer; font-size:14px; }
    .tabs button.active, .btn.primary { background:var(--accent); border-color:var(--accent); color:#042f2e; font-weight:700; }
    select, input { background:#0d1117; color:var(--text); border:1px solid #30363d; padding:8px 12px; border-radius:8px; font-size:14px; }
    .search-box { display:flex; gap:6px; flex:1; min-width:220px; }
    .search-box input { flex:1; }
    main { max-width:1280px; margin:0 auto; padding:16px; }
    .player-wrap { background:#000; border-radius:12px; overflow:hidden; margin-bottom:18px; display:none; border:1px solid #262c36; }
    .player-bar { background:var(--card); padding:10px 14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }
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
  <span class="brand">MySeed Tester</span>
  <div class="tabs">
    <button id="tab-movie" class="active" onclick="switchTab('movie')">أفلام</button>
    <button id="tab-series" onclick="switchTab('series')">مسلسلات</button>
  </div>
  <select id="catSelect" onchange="onCatChange()"><option value="">الكل</option></select>
  <div class="search-box">
    <input id="searchInput" placeholder="ابحث عن فيلم أو مسلسل..." onkeydown="if(event.key==='Enter') doSearch()" />
    <button class="btn primary" onclick="doSearch()">بحث</button>
  </div>
</header>
<main>
  <div id="playerWrap" class="player-wrap">
    <video id="video" playsinline controls></video>
    <div class="player-bar">
      <strong id="nowPlaying">-</strong>
      <span id="streamInfo" class="status" style="margin:0;"></span>
    </div>
  </div>
  <div id="seriesPanel" class="series-panel">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
      <strong id="seriesTitle"></strong>
      <select id="seasonSelect" onchange="renderEpisodes()"></select>
    </div>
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
<script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
<script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
<script>
let mode = 'movie', page = 1, searchQ = '', catsLoaded = {movie:null, series:null};
let currentSeries = null, plyr = null, hls = null;

async function loadCategories() {
  if (!catsLoaded[mode]) {
    catsLoaded[mode] = await (await fetch(`/api/categories?type=${mode}`)).json();
  }
  const sel = document.getElementById('catSelect');
  sel.innerHTML = '<option value="">الكل</option>' +
    catsLoaded[mode].map(c => `<option value="${c.slug}">${c.label}</option>`).join('');
}

async function loadList() {
  const st = document.getElementById('status');
  st.textContent = 'جاري جلب القائمة...';
  const cat = document.getElementById('catSelect').value;
  const url = searchQ
    ? `/api/search?type=${mode}&q=${encodeURIComponent(searchQ)}`
    : `/api/list?type=${mode}&cat=${encodeURIComponent(cat)}&page=${page}`;
  try {
    const resp = await fetch(url);
    const items = await resp.json();
    if (!resp.ok || !Array.isArray(items)) {
      window._items = [];
      document.getElementById('grid').innerHTML = '';
      st.textContent = 'خطأ: ' + ((items && items.error) ? items.error : resp.status);
      return;
    }
    window._items = items;
    document.getElementById('grid').innerHTML = window._items.map((it, idx) => `
      <div class="card" onclick="openItem(window._items[${idx}])">
        <img src="${it.poster}" loading="lazy" alt="">
        <div class="info">${it.title}</div>
      </div>
    `).join('');
    st.textContent = `تم عرض ${window._items.length} عنصر`;
  } catch (e) {
    st.textContent = 'تعذر جلب القائمة: ' + e;
  }
  document.getElementById('pageLabel').textContent = searchQ ? 'نتائج البحث' : `صفحة ${page}`;
}

function switchTab(m) {
  mode = m; page = 1; searchQ = '';
  document.getElementById('searchInput').value = '';
  document.getElementById('tab-movie').classList.toggle('active', m==='movie');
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
    currentSeries = await (await fetch(`/api/series?url=${encodeURIComponent(it.id)}`)).json();
    document.getElementById('seriesTitle').textContent = it.title;
    const sSel = document.getElementById('seasonSelect');
    const keys = Object.keys(currentSeries.seasons || {});
    sSel.innerHTML = keys.map(k => `<option value="${k}">الموسم ${k}</option>`).join('');
    document.getElementById('seriesPanel').style.display = 'block';
    renderEpisodes();
    window.scrollTo({top:0, behavior:'smooth'});
  } else {
    document.getElementById('seriesPanel').style.display = 'none';
    playTarget(it.id, it.title);
  }
}

function renderEpisodes() {
  const s = document.getElementById('seasonSelect').value;
  const eps = (currentSeries.seasons || {})[s] || [];
  window._eps = eps;
  document.getElementById('epsGrid').innerHTML = eps.map((ep, idx) =>
    `<button class="btn" onclick="playTarget(window._eps[${idx}].id, currentSeries.title + ' - ' + window._eps[${idx}].title)">${ep.title}</button>`
  ).join('');
  document.getElementById('status').textContent = `اختر حلقة (${eps.length} حلقة)`;
}

async function playTarget(targetUrl, label) {
  document.getElementById('status').textContent = 'جاري استخراج رابط التشغيل...';
  const res = await (await fetch(`/api/resolve?url=${encodeURIComponent(targetUrl)}`)).json();
  if (!res.ok || !res.url) {
    document.getElementById('status').textContent = res.error || 'فشل استخراج الرابط';
    return;
  }
  document.getElementById('playerWrap').style.display = 'block';
  document.getElementById('nowPlaying').textContent = label;
  document.getElementById('streamInfo').textContent = `بث مباشر (${res.type.toUpperCase()})`;

  const video = document.getElementById('video');
  const proxied = `/proxy?url=${encodeURIComponent(res.url)}&ref=${encodeURIComponent(res.referer || '')}`;
  if (hls) { hls.destroy(); hls = null; }
  if (!plyr) { plyr = new Plyr(video); }

  if (res.type === 'hls' && Hls.isSupported()) {
    hls = new Hls();
    hls.loadSource(proxied);
    hls.attachMedia(video);
    hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(()=>{}));
  } else {
    video.src = proxied;
    video.play().catch(()=>{});
  }
  document.getElementById('status').textContent = 'جاهز للتشغيل';
  window.scrollTo({top:0, behavior:'smooth'});
}

loadCategories().then(loadList);
</script>
</body>
</html>
"""


class MySeedHandler(BaseHTTPRequestHandler):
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
                t = qs.get("type", ["movie"])[0]
                return self._send_json(SERIES_CATEGORIES if t == "series" else MOVIE_CATEGORIES)

            if parsed.path == "/api/list":
                t = qs.get("type", ["movie"])[0]
                cat = qs.get("cat", [""])[0]
                page = int(qs.get("page", ["1"])[0] or "1")
                return self._send_json(load_list(t == "series", cat, page))

            if parsed.path == "/api/search":
                t = qs.get("type", ["movie"])[0]
                q = qs.get("q", [""])[0].strip()
                st = "series" if t == "series" else "movies"
                raw = http_get(f"{BASE_URL}/find/?word={urllib.parse.quote(q)}&type={st}")
                return self._send_json(parse_catalog_cards(raw, t == "series"))

            if parsed.path == "/api/series":
                return self._send_json(get_series_detail(qs.get("url", [""])[0]))

            if parsed.path == "/api/resolve":
                return self._send_json(resolve_stream(qs.get("url", [""])[0]))

            if parsed.path == "/proxy":
                target = qs.get("url", [""])[0]
                ref = qs.get("ref", [GATEWAY_REFERER])[0] or GATEWAY_REFERER
                if not target.startswith("http"):
                    self.send_error(400)
                    return
                headers = {"User-Agent": WEB_UA, "Referer": ref}
                if "Range" in self.headers:
                    headers["Range"] = self.headers["Range"]
                req = urllib.request.Request(target, headers=headers)
                with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as resp:
                    ctype = resp.headers.get("Content-Type", "application/octet-stream")
                    if "mpegurl" in ctype.lower() or ".m3u8" in target.lower():
                        text = resp.read().decode("utf-8", errors="ignore")
                        rewritten = []
                        for line in text.splitlines():
                            s = line.strip()
                            if s and not s.startswith("#"):
                                abs_u = urllib.parse.urljoin(target, s)
                                rewritten.append(
                                    f"/proxy?url={urllib.parse.quote(abs_u, safe='')}&ref={urllib.parse.quote(ref, safe='')}"
                                )
                            else:
                                rewritten.append(line)
                        out = "\n".join(rewritten).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                        self.send_header("Content-Length", str(len(out)))
                        self.end_headers()
                        self.wfile.write(out)
                        return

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
    print(f"MySeed Tester running on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), MySeedHandler).serve_forever()
