#!/usr/bin/env python3
"""
WeCima.bar API - Standalone Local Web Player & Tester
Uses the exact ApiClient headers + Plyr + hls.js + Range/UA-aware proxy.
Run: python3 wecima_bar_web.py
Open: http://127.0.0.1:8089
"""

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_BASE = "https://wecima.bar/api.php"
API_HEADERS = {
    "User-Agent": "okhttp/4.12.0",
    "X-App-Key": "sv_x9k2m7p4q8n3r6t1w5y0z",
    "X-App-Sig": "0de08ec6cd0526dcc699041ed8e6dfb3",
    "X-App-Chk": "cebe2159",
    "X-Device-ID": "3b29c9ef4e872d8a",
    "X-Device-Name": "Samsung SM-S901B",
}
HOST = "127.0.0.1"
PORT = 8089
SSL_CTX = ssl.create_default_context()


def api_get(params: dict) -> dict | list:
    qs = urllib.parse.urlencode(params)
    url = f"{API_BASE}?{qs}"
    req = urllib.request.Request(url, headers=API_HEADERS, method="GET")
    with urllib.request.urlopen(req, timeout=18, context=SSL_CTX) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
        return json.loads(raw)


def normalize_post(p: dict) -> dict:
    is_series = bool(p.get("series_slug") or p.get("season_slug"))
    return {
        "id": p.get("id"),
        "realid": p.get("realid") or p.get("id"),
        "title": p.get("title") or "",
        "thumbnail": p.get("thumbnail") or "",
        "year": p.get("release-year") or "",
        "is_series": is_series,
        "series_slug": p.get("series_slug") or "",
        "season_slug": p.get("season_slug") or "",
        "meta": p.get("meta") or {},
    }


HTML_PAGE = r"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>WeCima.bar API Tester</title>
  <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
  <style>
    :root { --bg:#0d1117; --card:#161b22; --accent:#2f81f7; --text:#f0f6fc; --muted:#8b949e; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
    header { position:sticky; top:0; z-index:10; background:#11161d; border-bottom:1px solid #262c36; padding:12px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    .brand { font-weight:800; font-size:18px; color:var(--accent); margin-left:8px; }
    .btn { background:#21262d; color:var(--text); border:1px solid #30363d; padding:8px 14px; border-radius:8px; cursor:pointer; font-size:14px; }
    .btn.primary { background:var(--accent); border-color:var(--accent); font-weight:700; }
    select, input { background:#0d1117; color:var(--text); border:1px solid #30363d; padding:8px 12px; border-radius:8px; font-size:14px; }
    .search-box { display:flex; gap:6px; flex:1; min-width:220px; }
    .search-box input { flex:1; }
    main { max-width:1280px; margin:0 auto; padding:16px; }
    .player-wrap { background:#000; border-radius:12px; overflow:hidden; margin-bottom:18px; display:none; border:1px solid #262c36; }
    .player-bar { background:var(--card); padding:10px 14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }
    .qualities { display:flex; flex-wrap:wrap; gap:6px; }
    .qualities button { background:#21262d; color:var(--text); border:1px solid #30363d; padding:5px 10px; border-radius:6px; cursor:pointer; font-size:12px; }
    .qualities button.active { background:var(--accent); border-color:var(--accent); }
    .detail-panel { background:var(--card); padding:14px; border-radius:10px; margin-bottom:16px; display:none; border:1px solid #262c36; }
    .eps-grid { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
    .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:14px; }
    .card { background:var(--card); border:1px solid #262c36; border-radius:10px; overflow:hidden; cursor:pointer; transition:transform .15s; }
    .card:hover { transform:translateY(-3px); border-color:var(--accent); }
    .card img { width:100%; aspect-ratio:2/3; object-fit:cover; background:#1f242c; display:block; }
    .card .info { padding:8px 10px; font-size:13px; line-height:1.35; }
    .badge { display:inline-block; font-size:11px; padding:2px 6px; border-radius:4px; background:#21262d; color:var(--muted); margin-top:4px; }
    .status { color:var(--muted); font-size:13px; margin:8px 0; }
    .pager { display:flex; justify-content:center; gap:10px; margin:20px 0; }
  </style>
</head>
<body>
<header>
  <span class="brand">WeCima.bar Tester</span>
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
  <div id="detailPanel" class="detail-panel">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;justify-content:space-between;">
      <strong id="detailTitle"></strong>
      <select id="seasonSelect" style="display:none;" onchange="loadEpisodes()"></select>
    </div>
    <p id="detailStory" class="status" style="margin:8px 0;"></p>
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
let page = 1, totalPages = 1, searchQ = '';
let plyr = null, hls = null;

async function loadCategories() {
  const cats = await (await fetch('/api/categories')).json();
  const sel = document.getElementById('catSelect');
  sel.innerHTML = '<option value="">الكل</option>' +
    cats.map(c => `<option value="${decodeURIComponent(c.slug)}">${c.name}</option>`).join('');
}

async function loadList() {
  const st = document.getElementById('status');
  st.textContent = 'جاري جلب القائمة...';
  const cat = document.getElementById('catSelect').value;
  const params = new URLSearchParams({ page: String(page) });
  if (searchQ) params.set('search', searchQ);
  else if (cat) params.set('category', cat);

  const data = await (await fetch(`/api/posts?${params.toString()}`)).json();
  const items = data.posts || [];
  totalPages = data.total_pages || 1;
  document.getElementById('grid').innerHTML = items.map(it => `
    <div class="card" onclick='openItem(${JSON.stringify(it)})'>
      <img src="${it.thumbnail}" loading="lazy" alt="">
      <div class="info">
        <div>${it.title}</div>
        <span class="badge">${it.is_series ? 'مسلسل' : 'فيلم'}${it.year ? ' • ' + it.year : ''}</span>
      </div>
    </div>
  `).join('');
  st.textContent = `تم عرض ${items.length} عنصر (إجمالي ${data.total || items.length})`;
  document.getElementById('pageLabel').textContent = `صفحة ${page} من ${totalPages}`;
}

function onCatChange() { page = 1; searchQ = ''; document.getElementById('searchInput').value = ''; loadList(); }
function doSearch() { searchQ = document.getElementById('searchInput').value.trim(); page = 1; loadList(); }
function changePage(d) { page = Math.max(1, Math.min(totalPages, page + d)); loadList(); }

async function openItem(it) {
  document.getElementById('status').textContent = 'جاري جلب التفاصيل...';
  const det = await (await fetch(`/api/detail?id=${encodeURIComponent(it.id)}`)).json();
  const post = det.post || it;
  const meta = post.meta || {};
  document.getElementById('detailPanel').style.display = 'block';
  document.getElementById('detailTitle').textContent = post.title || it.title;
  document.getElementById('detailStory').textContent = meta.story || '';

  const sSel = document.getElementById('seasonSelect');
  const epsGrid = document.getElementById('epsGrid');
  epsGrid.innerHTML = '';

  if (post.is_series && (det.seasons || []).length) {
    sSel.style.display = 'inline-block';
    sSel.innerHTML = det.seasons.map(s =>
      `<option value="${s.slug}" ${s.slug===post.season_slug?'selected':''}>${s.name}</option>`
    ).join('');
    await loadEpisodes();
  } else {
    sSel.style.display = 'none';
    await playRealId(post.realid || post.id, post.title, meta.download_links_list);
  }
  window.scrollTo({top:0, behavior:'smooth'});
}

async function loadEpisodes() {
  const slug = document.getElementById('seasonSelect').value;
  const eps = await (await fetch(`/api/episodes?season_slug=${encodeURIComponent(slug)}`)).json();
  const title = document.getElementById('detailTitle').textContent;
  document.getElementById('epsGrid').innerHTML = eps.map(ep => {
    const num = (ep.meta && ep.meta.number) ? `الحلقة ${ep.meta.number}` : ep.title;
    return `<button class="btn" onclick='playRealId("${ep.realid || ep.id}", ${JSON.stringify(title + " - " + num)}, ${JSON.stringify((ep.meta||{}).download_links_list || null)})'>${num}</button>`;
  }).join('');
  document.getElementById('status').textContent = `اختر حلقة (${eps.length} حلقة)`;
}

async function playRealId(realid, label, dlList) {
  document.getElementById('status').textContent = 'جاري جلب رابط البث...';
  const st = await (await fetch(`/api/stream?realid=${encodeURIComponent(realid)}`)).json();
  const sources = [];
  if (st.url) {
    const isHls = st.url.toLowerCase().includes('.m3u8');
    sources.push({ url: st.url, label: isHls ? 'بث مباشر HLS' : 'بث مباشر', type: isHls ? 'hls' : 'mp4', ua: st.user_agent || '' });
  }
  if (Array.isArray(dlList)) {
    for (const d of dlList) {
      const u = d.link || d.url || '';
      if (u) sources.push({ url: u, label: d.quality || d.resolution || 'MP4', type: u.includes('.m3u8') ? 'hls' : 'mp4', ua: st.user_agent || '' });
    }
  }
  if (!sources.length) {
    document.getElementById('status').textContent = 'لم يتم العثور على رابط تشغيل';
    return;
  }
  document.getElementById('playerWrap').style.display = 'block';
  document.getElementById('nowPlaying').textContent = label;
  const qDiv = document.getElementById('qualities');
  qDiv.innerHTML = sources.map((s, idx) =>
    `<button class="${idx===0?'active':''}" onclick='playSource(${JSON.stringify(s)}, this)'>${s.label} (${s.type.toUpperCase()})</button>`
  ).join('');
  playSource(sources[0], qDiv.firstChild);
  document.getElementById('status').textContent = 'جاهز للتشغيل';
}

function playSource(src, btn) {
  document.querySelectorAll('#qualities button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  const video = document.getElementById('video');
  const proxied = `/proxy?url=${encodeURIComponent(src.url)}&ua=${encodeURIComponent(src.ua || '')}`;
  document.getElementById('streamInfo').textContent = `${src.type.toUpperCase()} • ${src.label}`;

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


class WeCimaBarHandler(BaseHTTPRequestHandler):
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
                return self._send_json(api_get({"action": "categories"}))

            if parsed.path == "/api/posts":
                params = {
                    "action": "posts",
                    "page": qs.get("page", ["1"])[0],
                    "per_page": "20",
                }
                if qs.get("search", [""])[0].strip():
                    params["search"] = qs["search"][0].strip()
                elif qs.get("category", [""])[0].strip():
                    params["category"] = qs["category"][0].strip()
                else:
                    params["type"] = "all"
                data = api_get(params)
                posts = [normalize_post(p) for p in (data.get("posts") or [])]
                return self._send_json({
                    "posts": posts,
                    "total": data.get("total", len(posts)),
                    "total_pages": data.get("total_pages", 1),
                    "page": data.get("page", 1),
                })

            if parsed.path == "/api/detail":
                pid = qs.get("id", [""])[0]
                data = api_get({"action": "posts", "id": pid})
                arr = data.get("posts") or []
                post = normalize_post(arr[0]) if arr else {}
                seasons = []
                if post.get("series_slug"):
                    seasons = api_get({"action": "seasons", "series_slug": post["series_slug"]})
                    if not isinstance(seasons, list):
                        seasons = []
                return self._send_json({"post": post, "seasons": seasons})

            if parsed.path == "/api/episodes":
                slug = qs.get("season_slug", [""])[0]
                data = api_get({
                    "action": "posts",
                    "season_slug": slug,
                    "page": "1",
                    "per_page": "100",
                })
                eps = [normalize_post(p) for p in (data.get("posts") or [])]
                eps.sort(key=lambda x: int(str((x.get("meta") or {}).get("number") or "0") or 0))
                return self._send_json(eps)

            if parsed.path == "/api/stream":
                rid = qs.get("realid", [""])[0]
                return self._send_json(api_get({"action": "stream", "realid": rid}))

            if parsed.path == "/proxy":
                target = qs.get("url", [""])[0]
                ua = qs.get("ua", [""])[0] or API_HEADERS["User-Agent"]
                if not target.startswith("http"):
                    self.send_error(400)
                    return
                headers = {"User-Agent": ua}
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
                                    f"/proxy?url={urllib.parse.quote(abs_u, safe='')}&ua={urllib.parse.quote(ua, safe='')}"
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
    print(f"WeCima.bar Tester running on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), WeCimaBarHandler).serve_forever()
