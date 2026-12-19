import html
import http.server
import json
import re
import socketserver
import urllib.parse
import urllib.request

BASE = "https://aloytv.co"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"


def fetch_text(url, referer=f"{BASE}/"):
    last_err = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
            return urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        except Exception as e:
            last_err = e
    raise last_err


def resolve_stream(slug):
    servers_url = f"{BASE}/watch/{slug}/servers/"
    page_html = fetch_text(servers_url, referer=f"{BASE}/{slug}/")
    urls = sorted(
        set(
            re.findall(
                r"https?://(?!aloytv\.co|fonts\.|api\.w\.org|wp-statistics|bvtpk\.com|tagivi\.com|static\.cloudflareinsights)[^\s\"'<>\\]+",
                page_html,
            )
        )
    )
    servers = [
        u for u in urls
        if not u.endswith("aloytv.app/") and not u.endswith("aloytv.blog/") and not u.endswith("aloytv.tech/")
    ]

    ok_links = [s for s in servers if "ok.ru/videoembed/" in s]
    for ok_url in ok_links:
        try:
            ok_html = fetch_text(ok_url, referer=ok_url)
            m = re.search(r'data-options="([^"]+)"', ok_html)
            if not m:
                continue
            data = json.loads(html.unescape(m.group(1)))
            meta = data.get("flashvars", {}).get("metadata")
            if isinstance(meta, str):
                meta = json.loads(meta)
            if not isinstance(meta, dict):
                continue
            mp4s = [
                {"quality": v.get("name", "mp4"), "url": v.get("url")}
                for v in meta.get("videos", [])
                if v.get("url")
            ]
            hls = meta.get("hlsManifestUrl", "")
            if mp4s or hls:
                return {"mode": "direct", "hls": hls, "mp4": mp4s, "servers": servers}
        except Exception:
            continue

    return {"mode": "no_direct", "hls": "", "mp4": [], "servers": servers}


HTML_PAGE = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AloyTV — مشغل مباشر</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
  <script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.15/dist/hls.min.js"></script>
  <script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
  <style>
    :root {
      --bg: #070910; --surface: rgba(16, 22, 36, 0.92); --surface-2: #172034;
      --surface-3: #212d49; --border: rgba(255, 255, 255, 0.08);
      --text: #f4f7fc; --muted: #94a3b8; --accent: #f59e0b; --plyr-color-main: #f59e0b;
    }
    * { box-sizing: border-box; }
    html, body {
      margin: 0; font-family: "Cairo", sans-serif;
      background: radial-gradient(900px 500px at 85% -10%, rgba(245,158,11,0.12), transparent 60%), var(--bg);
      color: var(--text); min-height: 100vh; user-select: none; -webkit-user-select: none;
    }
    input { user-select: text; -webkit-user-select: text; font-family: inherit; }
    button, select { font-family: inherit; }
    .container { max-width: 1320px; margin: 0 auto; padding: 16px; }
    .topbar {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
      padding: 14px 18px; background: var(--surface); border: 1px solid var(--border); border-radius: 16px; margin-bottom: 16px;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .logo {
      width: 42px; height: 42px; border-radius: 12px; background: linear-gradient(135deg, #f59e0b, #d97706);
      display: grid; place-items: center; font-weight: 800; font-size: 1.2rem; color: #090b10;
    }
    .brand h1 { margin: 0; font-size: 1.2rem; }
    .brand p { margin: 0; font-size: 0.8rem; color: var(--muted); }
    .controls { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }
    .search-input {
      flex: 1; min-width: 210px; padding: 11px 14px; border-radius: 12px;
      border: 1px solid var(--border); background: var(--surface); color: var(--text); outline: none;
    }
    .cat-select {
      padding: 11px 14px; border-radius: 12px; border: 1px solid var(--border);
      background: var(--surface-2); color: var(--text); font-weight: 700; max-width: 260px;
    }
    .btn-primary {
      padding: 11px 20px; border-radius: 12px; border: 0; background: #f59e0b;
      color: #090b10; font-weight: 800; cursor: pointer;
    }
    .player-card {
      display: none; background: var(--surface); border: 1px solid var(--border);
      border-radius: 18px; overflow: hidden; margin-bottom: 18px;
    }
    .player-card.show { display: block; }
    .stage { position: relative; width: 100%; aspect-ratio: 16 / 9; background: #000; }
    .stage .plyr, .stage video { width: 100%; height: 100%; }
    .plyr--video { height: 100%; font-family: "Cairo", sans-serif; }
    .player-bar {
      padding: 12px 16px; display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: center; gap: 10px; border-top: 1px solid var(--border);
    }
    .pill {
      padding: 4px 12px; border-radius: 999px; font-size: 0.78rem; font-weight: 700;
      background: var(--surface-2); border: 1px solid var(--border); color: var(--muted);
    }
    .btn-ghost {
      background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
      padding: 7px 13px; border-radius: 10px; font-weight: 700; cursor: pointer;
    }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 14px; }
    .card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 15px;
      overflow: hidden; cursor: pointer; text-align: right; color: var(--text); padding: 0; transition: 0.2s;
    }
    .card:hover { transform: translateY(-3px); border-color: rgba(245,158,11,0.5); }
    .thumb { width: 100%; aspect-ratio: 16 / 10; background: #0d121d; overflow: hidden; }
    .thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .card-body { padding: 10px 12px; }
    .card-title {
      font-size: 0.88rem; font-weight: 700; display: -webkit-box;
      -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
    }
  </style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <div class="brand">
        <div class="logo">A</div>
        <div><h1>AloyTV — المشغل المباشر</h1><p>يعمل بمشغل Plyr بدون أي iframe</p></div>
      </div>
      <span class="pill" id="statusPill">جاهز</span>
    </header>

    <div class="controls">
      <input type="search" class="search-input" id="searchInput" placeholder="ابحث عن فيلم أو مسلسل..." />
      <select class="cat-select" id="catSelect"><option value="">كل الفئات (الأحدث)</option></select>
      <button class="btn-primary" id="searchBtn">بحث</button>
    </div>

    <section class="player-card" id="playerCard">
      <div class="stage" id="stage"></div>
      <div class="player-bar">
        <div>
          <h2 id="nowTitle" style="margin:0;font-size:1.02rem;">—</h2>
          <span id="streamInfo" style="font-size:0.8rem;color:var(--muted);">—</span>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <select class="cat-select" id="qualitySelect" style="display:none;padding:6px 10px;"></select>
          <button class="btn-ghost" id="toggleJsonBtn">إظهار الروابط (JSON)</button>
          <button class="btn-ghost" id="closeBtn">إغلاق</button>
        </div>
      </div>
      <pre id="jsonBox" style="display:none;margin:0;padding:12px 16px;background:#090d16;border-top:1px solid var(--border);color:#93c5fd;font-size:0.78rem;direction:ltr;text-align:left;overflow-x:auto;user-select:text;-webkit-user-select:text;"></pre>
    </section>

    <div class="grid" id="grid"></div>
    <div style="text-align:center;margin-top:18px;">
      <button class="btn-ghost" id="moreBtn" style="display:none;padding:10px 26px;">تحميل المزيد</button>
    </div>
  </div>

  <script>
    document.addEventListener("contextmenu", e => e.preventDefault());
    const API = "https://aloytv.co/wp-json/wp/v2";
    let page = 1, totalPages = 1, currentCat = "", currentSearch = "", plyr = null, hls = null;

    const catSelect = document.getElementById("catSelect");
    const searchInput = document.getElementById("searchInput");
    const searchBtn = document.getElementById("searchBtn");
    const grid = document.getElementById("grid");
    const statusPill = document.getElementById("statusPill");
    const moreBtn = document.getElementById("moreBtn");
    const playerCard = document.getElementById("playerCard");
    const stage = document.getElementById("stage");
    const nowTitle = document.getElementById("nowTitle");
    const streamInfo = document.getElementById("streamInfo");
    const qualitySelect = document.getElementById("qualitySelect");
    const closeBtn = document.getElementById("closeBtn");
    const toggleJsonBtn = document.getElementById("toggleJsonBtn");
    const jsonBox = document.getElementById("jsonBox");

    function decodeHtml(s) {
      const t = document.createElement("textarea"); t.innerHTML = s || ""; return t.value;
    }

    async function loadCategories() {
      const cats = await (await fetch(`${API}/categories?per_page=50`)).json();
      cats.filter(c => c.count > 0).forEach(c => {
        const o = document.createElement("option");
        o.value = c.id; o.textContent = `${decodeHtml(c.name)} (${c.count})`;
        catSelect.appendChild(o);
      });
    }

    async function loadPosts(append = false) {
      if (!append) { page = 1; grid.innerHTML = ""; }
      statusPill.textContent = "جاري التحميل...";
      const p = new URLSearchParams({ page: String(page), per_page: "20", _embed: "wp:featuredmedia" });
      if (currentCat) p.set("categories", currentCat);
      if (currentSearch) p.set("search", currentSearch);

      const res = await fetch(`${API}/posts?${p.toString()}`);
      totalPages = parseInt(res.headers.get("X-WP-TotalPages") || "1", 10);
      const posts = await res.json();
      statusPill.textContent = "متصل";

      posts.forEach(item => {
        const title = decodeHtml(item.title?.rendered || "");
        const thumb = item._embedded?.["wp:featuredmedia"]?.[0]?.source_url || "";
        const btn = document.createElement("button");
        btn.className = "card";
        btn.innerHTML = `<div class="thumb">${thumb ? `<img src="${thumb}" loading="lazy"/>` : ""}</div><div class="card-body"><div class="card-title">${title}</div></div>`;
        btn.onclick = () => playPost(item.slug, title, thumb);
        grid.appendChild(btn);
      });
      moreBtn.style.display = page < totalPages ? "inline-block" : "none";
    }

    function cleanup() {
      if (hls) { hls.destroy(); hls = null; }
      if (plyr) { plyr.destroy(); plyr = null; }
      stage.innerHTML = "";
      qualitySelect.style.display = "none";
      qualitySelect.innerHTML = "";
    }

    async function playPost(slug, title, poster) {
      cleanup();
      playerCard.classList.add("show");
      playerCard.scrollIntoView({ behavior: "smooth", block: "start" });
      nowTitle.textContent = title;
      streamInfo.textContent = "جاري استخراج رابط الفيديو المباشر...";

      const data = await (await fetch(`/api/resolve?slug=${encodeURIComponent(slug)}`)).json();
      jsonBox.textContent = JSON.stringify(data, null, 2);
      if (data.mode !== "direct") {
        streamInfo.textContent = "لا يوجد سيرفر ok.ru مباشر لهذا العمل (يحتوي على سيرفرات تضمين فقط).";
        return;
      }

      const video = document.createElement("video");
      video.playsInline = true; video.controls = true;
      if (poster) video.poster = poster;
      stage.appendChild(video);

      if (data.mp4 && data.mp4.length > 0) {
        const best = data.mp4[data.mp4.length - 1];
        video.src = best.url;
        qualitySelect.style.display = "inline-block";
        data.mp4.forEach((m, idx) => {
          const o = document.createElement("option");
          o.value = m.url; o.textContent = `جودة: ${m.quality}`;
          if (idx === data.mp4.length - 1) o.selected = true;
          qualitySelect.appendChild(o);
        });
        qualitySelect.onchange = () => {
          const cur = video.currentTime;
          video.src = qualitySelect.value;
          video.currentTime = cur;
          video.play().catch(() => {});
        };
        plyr = new Plyr(video, { autoplay: true });
        streamInfo.textContent = `يعمل الآن مباشرة في Plyr (${best.quality} MP4)`;
      } else if (data.hls && window.Hls && Hls.isSupported()) {
        hls = new Hls(); hls.loadSource(data.hls); hls.attachMedia(video);
        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          plyr = new Plyr(video, { autoplay: true });
          streamInfo.textContent = "يعمل الآن مباشرة في Plyr (HLS)";
        });
      }
    }

    toggleJsonBtn.onclick = () => {
      const show = jsonBox.style.display === "none";
      jsonBox.style.display = show ? "block" : "none";
      toggleJsonBtn.textContent = show ? "إخفاء الروابط (JSON)" : "إظهار الروابط (JSON)";
    };
    closeBtn.onclick = () => { cleanup(); jsonBox.style.display = "none"; playerCard.classList.remove("show"); };
    catSelect.onchange = () => { currentCat = catSelect.value; loadPosts(false); };
    searchBtn.onclick = () => { currentSearch = searchInput.value.trim(); loadPosts(false); };
    searchInput.addEventListener("keydown", e => { if (e.key === "Enter") { currentSearch = searchInput.value.trim(); loadPosts(false); } });
    moreBtn.onclick = () => { page++; loadPosts(true); };

    loadCategories();
    loadPosts(false);
  </script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/resolve":
            qs = urllib.parse.parse_qs(parsed.query)
            slug = qs.get("slug", [""])[0]
            try:
                res = resolve_stream(slug)
            except Exception as e:
                res = {"mode": "error", "error": str(e)}
            body = json.dumps(res, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    port = 8080
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        print(f"افتح المتصفح على الرابط: http://127.0.0.1:{port}")
        httpd.serve_forever()
