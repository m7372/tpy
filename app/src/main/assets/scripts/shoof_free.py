#!/usr/bin/env python3
"""
Shoffree (shoffree.cc) - Standalone Local Web Player & Tester
Replicates ShoffreeRepository.kt logic with Plyr + hls.js + Range-aware proxy.
Run: python3 shoffree_web.py
Open: http://127.0.0.1:8088
"""

import html as html_lib
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_URL = "https://shoffree.cc"
STREEM_KEY = "b3ad5e429ee8fc4f4d0654dbd214e851"
WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HOST = "127.0.0.1"
PORT = 8088

SSL_CTX = ssl.create_default_context()


def http_get(url: str, referer: str = BASE_URL, timeout: int = 18) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": WEB_UA,
            "Referer": referer,
            "Accept-Language": "ar,en;q=0.9",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def http_post_form(url: str, referer: str, data: dict, timeout: int = 18) -> str:
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "User-Agent": WEB_UA,
            "Referer": referer,
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def parse_categories(section: str) -> list[dict]:
    try:
        raw = http_get(f"{BASE_URL}/{section}")
    except Exception:
        return []
    rx = re.compile(
        rf"""<a[^>]+href=["']{re.escape(BASE_URL)}/{section}/([^"'/]+)["'][^>]*>([^<]+)</a>""",
        re.IGNORECASE,
    )
    seen = set()
    out = []
    for m in rx.finditer(raw):
        slug = m.group(1).strip()
        label = html_lib.unescape(m.group(2).strip())
        if slug and slug.lower() != "page" and not slug.isdigit() and label and slug not in seen:
            seen.add(slug)
            out.append({"slug": slug, "label": label})
    return out


def parse_catalog_cards(raw_html: str, is_series: bool) -> list[dict]:
    if not raw_html:
        return []
    seg = "serie" if is_series else "movie"
    anchor_rx = re.compile(
        rf"""<a[^>]+href=["']({re.escape(BASE_URL)}/{seg}/[^"'#?]+)["'][^>]*>(.*?)</a>""",
        re.IGNORECASE | re.DOTALL,
    )
    data_src_rx = re.compile(r"""data-src=["']([^"']+)["']""", re.IGNORECASE)
    src_rx = re.compile(r"""src=["'](https?://[^"']+)["']""", re.IGNORECASE)
    alt_rx = re.compile(r"""alt=["']([^"']+)["']""", re.IGNORECASE)
    title_rx = re.compile(r"""title=["']([^"']+)["']""", re.IGNORECASE)
    year_rx = re.compile(r"""\((\d{4})\)""")

    seen = set()
    items = []
    for m in anchor_rx.finditer(raw_html):
        url = m.group(1).strip()
        if url in seen:
            continue
        seen.add(url)
        block = m.group(0)
        inner = m.group(2)

        poster = ""
        pm = data_src_rx.search(inner) or src_rx.search(inner)
        if pm:
            poster = pm.group(1).strip()

        raw_title = ""
        am = alt_rx.search(inner)
        if am:
            raw_title = am.group(1).strip()
        else:
            tm = title_rx.search(block)
            if tm:
                raw_title = tm.group(1).strip()
                for prefix in ("مشاهدة وتحميل فيلم ", "مشاهدة وتحميل مسلسل "):
                    if raw_title.startswith(prefix):
                        raw_title = raw_title[len(prefix):]
                if raw_title.endswith(" مترجم"):
                    raw_title = raw_title[:-6]
                raw_title = raw_title.strip()
        if not raw_title:
            raw_title = url.rstrip("/").rsplit("/", 1)[-1]

        clean_title = html_lib.unescape(raw_title)
        ym = year_rx.search(clean_title)
        items.append({
            "id": url,
            "title": clean_title,
            "poster": poster,
            "year": ym.group(1) if ym else "",
            "type": "series" if is_series else "movie",
        })
    return items


def extract_meta(raw_html: str, prop: str) -> str:
    rx = re.compile(
        rf"""<meta[^>]+(?:property|name)=["']{re.escape(prop)}["'][^>]+content=["']([^"']+)["']""",
        re.IGNORECASE,
    )
    m = rx.search(raw_html)
    return html_lib.unescape(m.group(1).strip()) if m else ""


def get_series_detail(url: str) -> dict:
    raw = http_get(url)
    plot = extract_meta(raw, "og:description") or "لا يوجد وصف متاح"
    thumb = extract_meta(raw, "og:image")
    title = extract_meta(raw, "og:title")

    def extract_eps(season_html: str) -> list[dict]:
        ep_rx = re.compile(
            rf"""<a[^>]+href=["']({re.escape(BASE_URL)}/watch/[^"'#?]+)["'][^>]*>(.*?)</a>""",
            re.IGNORECASE | re.DOTALL,
        )
        seen = set()
        eps = []
        for m in ep_rx.finditer(season_html):
            ep_url = m.group(1).strip()
            if ep_url in seen:
                continue
            seen.add(ep_url)
            txt = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip())
            num_m = re.search(r"episode-(\d+)", ep_url, re.I) or re.search(r"الحلقة\s*(\d+)", txt)
            ep_num = int(num_m.group(1)) if num_m else (len(eps) + 1)
            eps.append({"num": ep_num, "title": f"الحلقة {ep_num}", "id": ep_url})
        eps.sort(key=lambda x: x["num"])
        return eps

    seasons = {}
    prefix_m = re.search(rf"{re.escape(BASE_URL)}/serie/(.+?)-s\d+", url, re.I)
    if prefix_m:
        prefix = re.escape(prefix_m.group(1))
        for sm in re.finditer(rf"""({re.escape(BASE_URL)}/serie/{prefix}-s(\d+)[^"'<> ]*)""", raw, re.I):
            s_url = sm.group(1).strip()
            s_num = int(sm.group(2))
            seasons.setdefault(s_num, s_url)

    cur_m = re.search(r"-s(\d+)", url, re.I)
    cur_s = int(cur_m.group(1)) if cur_m else 1
    seasons.setdefault(cur_s, url)

    season_eps = {}
    for s_num in sorted(seasons.keys()):
        s_url = seasons[s_num]
        s_html = raw if s_url == url else http_get(s_url)
        eps = extract_eps(s_html)
        if eps:
            season_eps[str(s_num)] = eps

    return {"title": title, "plot": plot, "poster": thumb, "seasons": season_eps}


def resolve_sources_endpoint(target_id: str) -> tuple[str, str] | None:
    t = target_id.strip()
    if t.startswith("movie/"):
        mid = t[len("movie/"):]
        return f"{BASE_URL}/streem/sources/movie/{mid}", f"{BASE_URL}/streem/watch/movie/{mid}"
    if t.startswith("serie/"):
        rest = t[len("serie/"):]
        return f"{BASE_URL}/streem/sources/serie/{rest}", f"{BASE_URL}/streem/watch/serie/{rest}"

    if "/movie/" in t.lower():
        movie_html = http_get(t)
        dl_m = re.search(rf"{re.escape(BASE_URL)}/download/movie/(\d+)", movie_html, re.I)
        if dl_m:
            mid = dl_m.group(1)
            return f"{BASE_URL}/streem/sources/movie/{mid}", f"{BASE_URL}/streem/watch/movie/{mid}"
        wm = re.search(rf"""href=["']({re.escape(BASE_URL)}/watch/[^"'#?]+)["']""", movie_html, re.I)
        watch_url = wm.group(1).strip() if wm else t.replace("/movie/", "/watch/")
    else:
        watch_url = t

    watch_html = http_get(watch_url)
    sm = re.search(rf"{re.escape(BASE_URL)}/streem/watch/(serie/\d+/\d+|movie/\d+)", watch_html, re.I)
    if sm:
        path = sm.group(1)
        return f"{BASE_URL}/streem/sources/{path}", f"{BASE_URL}/streem/watch/{path}"
    dm = re.search(rf"{re.escape(BASE_URL)}/download/(serie/\d+/\d+|movie/\d+)", watch_html, re.I)
    if dm:
        path = dm.group(1)
        return f"{BASE_URL}/streem/sources/{path}", f"{BASE_URL}/streem/watch/{path}"
    return None


def resolve_sources(target_id: str) -> dict:
    ep = resolve_sources_endpoint(target_id)
    if not ep:
        return {"ok": False, "error": "لم يتم العثور على رابط السيرفر", "sources": []}
    sources_url, referer_url = ep
    for srv in range(1, 5):
        try:
            raw = http_post_form(sources_url, referer_url, {"key": STREEM_KEY, "server": str(srv)})
            data = json.loads(raw)
        except Exception:
            continue
        if str(data.get("server_status", "")).lower() != "online":
            continue
        arr = data.get("sources") or []
        parsed = []
        for item in arr:
            file_url = (item.get("file") or "").strip()
            if not file_url:
                continue
            label = (item.get("label") or "").strip()
            raw_type = (item.get("type") or "").lower()
            is_hls = "mpegurl" in raw_type or "hls" in raw_type or ".m3u8" in file_url.lower() or "/m3u8/" in file_url.lower()
            hm = re.search(r"(\d{3,4})p", label)
            height = int(hm.group(1)) if hm else 0
            parsed.append({
                "url": file_url,
                "label": label or (f"{height}p" if height else ("HLS" if is_hls else "MP4")),
                "height": height,
                "type": "hls" if is_hls else "mp4",
                "referer": referer_url,
            })
        if parsed:
            parsed.sort(key=lambda x: (0 if x["type"] == "mp4" else 1, -x["height"]))
            return {"ok": True, "server": srv, "referer": referer_url, "sources": parsed}
    return {"ok": False, "error": "السيرفرات غير متاحة حالياً", "sources": []}


HTML_PAGE = r"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Shoffree Tester - شوف فري</title>
  <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
  <style>
    :root { --bg:#0d1117; --card:#161b22; --accent:#e50914; --text:#f0f6fc; --muted:#8b949e; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
    header { position:sticky; top:0; z-index:10; background:#11161d; border-bottom:1px solid #262c36; padding:12px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    .brand { font-weight:800; font-size:18px; color:var(--accent); margin-left:10px; }
    .tabs button, .btn { background:#21262d; color:var(--text); border:1px solid #30363d; padding:8px 14px; border-radius:8px; cursor:pointer; font-size:14px; }
    .tabs button.active, .btn.primary { background:var(--accent); border-color:var(--accent); font-weight:700; }
    select, input { background:#0d1117; color:var(--text); border:1px solid #30363d; padding:8px 12px; border-radius:8px; font-size:14px; }
    .search-box { display:flex; gap:6px; flex:1; min-width:220px; }
    .search-box input { flex:1; }
    main { max-width:1280px; margin:0 auto; padding:16px; }
    .player-wrap { background:#000; border-radius:12px; overflow:hidden; margin-bottom:18px; display:none; border:1px solid #262c36; }
    .player-bar { background:var(--card); padding:10px 14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }
    .qualities { display:flex; flex-wrap:wrap; gap:6px; }
    .qualities button { background:#21262d; color:var(--text); border:1px solid #30363d; padding:5px 10px; border-radius:6px; cursor:pointer; font-size:12px; }
    .qualities button.active { background:var(--accent); border-color:var(--accent); }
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
  <span class="brand">Shoffree Tester</span>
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
      <div>
        <strong id="nowPlaying">-</strong>
        <div id="streamInfo" class="status" style="margin:2px 0 0;"></div>
      </div>
      <div id="qualities" class="qualities"></div>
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
    <button class="btn" id="prevBtn" onclick="changePage(-1)">السابق</button>
    <span id="pageLabel" style="align-self:center;">صفحة 1</span>
    <button class="btn" id="nextBtn" onclick="changePage(1)">التالي</button>
  </div>
</main>
<script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
<script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
<script>
let mode = 'movie', page = 1, searchQ = '', catsLoaded = {movie:null, series:null};
let currentSeries = null, plyr = null, hls = null;

async function loadCategories() {
  if (!catsLoaded[mode]) {
    const r = await fetch(`/api/categories?type=${mode}`);
    catsLoaded[mode] = await r.json();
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
  const items = await (await fetch(url)).json();
  const grid = document.getElementById('grid');
  grid.innerHTML = items.map(it => `
    <div class="card" onclick='openItem(${JSON.stringify(it)})'>
      <img src="${it.poster}" loading="lazy" alt="">
      <div class="info">${it.title}</div>
    </div>
  `).join('');
  st.textContent = `تم عرض ${items.length} عنصر`;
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
  document.getElementById('epsGrid').innerHTML = eps.map(ep =>
    `<button class="btn" onclick='playTarget("${ep.id}", "${currentSeries.title} - ${ep.title}")'>${ep.title}</button>`
  ).join('');
  document.getElementById('status').textContent = `اختر حلقة (${eps.length} حلقة)`;
}

async function playTarget(targetId, label) {
  document.getElementById('status').textContent = 'جاري استخراج روابط التشغيل...';
  const res = await (await fetch(`/api/resolve?id=${encodeURIComponent(targetId)}`)).json();
  if (!res.ok || !res.sources.length) {
    document.getElementById('status').textContent = res.error || 'فشل استخراج الرابط';
    return;
  }
  document.getElementById('playerWrap').style.display = 'block';
  document.getElementById('nowPlaying').textContent = label;
  const qDiv = document.getElementById('qualities');
  qDiv.innerHTML = res.sources.map((s, idx) =>
    `<button class="${idx===0?'active':''}" onclick='playSource(${JSON.stringify(s)}, this)'>${s.label} (${s.type.toUpperCase()})</button>`
  ).join('');
  playSource(res.sources[0], qDiv.firstChild);
  window.scrollTo({top:0, behavior:'smooth'});
}

function playSource(src, btn) {
  document.querySelectorAll('#qualities button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  const video = document.getElementById('video');
  const proxied = `/proxy?url=${encodeURIComponent(src.url)}&ref=${encodeURIComponent(src.referer || '')}`;
  document.getElementById('streamInfo').textContent = `سيرفر مباشر (${src.type.toUpperCase()}) - ${src.label}`;

  if (hls) { hls.destroy(); hls = null; }
  if (!plyr) { plyr = new Plyr(video); }

  if (src.type === 'hls' && Hls.isSupported()) {
    hls = new Hls();
    hls.loadSource(proxied);
    hls.attachMedia(video);
    hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(()=>{}));
  } else {
    video.src = proxied;
    video.play().catch(()=>{});
  }
}

loadCategories().then(loadList);
</script>
</body>
</html>
"""


class ShoffreeHandler(BaseHTTPRequestHandler):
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

        if parsed.path == "/api/categories":
            t = qs.get("type", ["movie"])[0]
            sec = "series" if t == "series" else "movies"
            return self._send_json(parse_categories(sec))

        if parsed.path == "/api/list":
            t = qs.get("type", ["movie"])[0]
            cat = qs.get("cat", [""])[0].strip()
            page = int(qs.get("page", ["1"])[0] or "1")
            sec = "series" if t == "series" else "movies"
            base = f"{BASE_URL}/{sec}/{cat}" if cat else f"{BASE_URL}/{sec}"
            url = base if page <= 1 else f"{base}/page/{page}"
            raw = http_get(url)
            return self._send_json(parse_catalog_cards(raw, t == "series"))

        if parsed.path == "/api/search":
            t = qs.get("type", ["movie"])[0]
            q = qs.get("q", [""])[0].strip()
            raw = http_get(f"{BASE_URL}/search?query={urllib.parse.quote(q)}")
            return self._send_json(parse_catalog_cards(raw, t == "series"))

        if parsed.path == "/api/series":
            url = qs.get("url", [""])[0]
            return self._send_json(get_series_detail(url))

        if parsed.path == "/api/resolve":
            tid = qs.get("id", [""])[0]
            return self._send_json(resolve_sources(tid))

        if parsed.path == "/proxy":
            target = qs.get("url", [""])[0]
            ref = qs.get("ref", [BASE_URL])[0] or BASE_URL
            if not target.startswith("http"):
                self.send_error(400)
                return
            headers = {"User-Agent": WEB_UA, "Referer": ref}
            if "Range" in self.headers:
                headers["Range"] = self.headers["Range"]
            req = urllib.request.Request(target, headers=headers)
            try:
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
            except urllib.error.HTTPError as e:
                self.send_error(e.code, str(e))
            except Exception as e:
                self.send_error(502, str(e))
            return

        self.send_error(404)


if __name__ == "__main__":
    print(f"Shoffree Tester running on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), ShoffreeHandler).serve_forever()
