#!/usr/bin/env python3
"""
AnimeTom.live Local Test Server (Port 8086)
Pure Python stdlib (no external packages required).
Connects directly to https://api.animetom.live/api for:
- All Anime (2,339+), TV Series (1,726+), Movies (329+), Latest Episodes, Search
- Episode list + Direct HLS (m3u8) / Storage MP4 / Embed Server playback
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8086
API_BASE = "https://api.animetom.live/api"
UA = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)


def api_get(path: str, params: dict | None = None, timeout: int = 15):
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "application/json",
            "Origin": "https://animetom.live",
            "Referer": "https://animetom.live/",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8", "ignore"))


def normalize_anime(a: dict) -> dict:
    return {
        "id": a.get("_id") or a.get("id") or "",
        "slug": a.get("slug") or "",
        "title": a.get("titleArabic") or a.get("title") or a.get("titleEnglish") or "",
        "titleEn": a.get("titleEnglish") or a.get("title") or "",
        "description": a.get("description") or "",
        "poster": a.get("r2CoverImage") or a.get("coverImage") or a.get("poster") or "",
        "banner": a.get("r2BannerImage") or a.get("bannerImage") or "",
        "type": a.get("type") or "",
        "year": a.get("year") or "",
        "rating": a.get("rating") or "",
        "status": a.get("status") or "",
        "genres": a.get("genres") or [],
        "episodesCount": a.get("publishedEpisodes") or a.get("episodes") or 0,
    }


def fetch_episode_playback(ep_id: str) -> dict:
    st, ep_res = api_get(f"/anime/episodes/{urllib.parse.quote(ep_id)}")
    ep = ep_res.get("data") or {}
    sources = []
    seen = set()

    def add_src(label: str, url: str, kind: str):
        u = (url or "").strip()
        if not (u.startswith("http") or u.startswith("/")) or u in seen:
            return
        seen.add(u)
        sources.append({"label": label, "url": u, "kind": kind})

    # 1) Direct API HLS endpoint FIRST (signed R2 segments; pub-*.r2.dev raw URLs return 401)
    hls_url = f"{API_BASE}/hls/{urllib.parse.quote(ep_id)}?file=master.m3u8"
    try:
        req = urllib.request.Request(
            hls_url,
            headers={"User-Agent": UA, "Origin": "https://animetom.live", "Referer": "https://animetom.live/"},
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            head = r.read(256).decode("utf-8", "ignore")
            if r.status == 200 and "#EXTM3U" in head:
                proxied = f"/api/hls-proxy?url={urllib.parse.quote(hls_url, safe='')}"
                sources.append({
                    "label": "AnimeTom HLS (مباشر 1080p/720p/480p)",
                    "url": proxied,
                    "direct_url": hls_url,
                    "kind": "hls",
                })
                seen.add(hls_url)
    except Exception:
        pass

    # 2) Listed servers from episode object (skip private pub-*.r2.dev URLs that return 401)
    for s in ep.get("servers") or []:
        name = s.get("name") or "Server"
        u = (s.get("url") or s.get("embedUrl") or "").strip()
        if ".r2.dev/" in u.lower():
            continue
        stype = (s.get("type") or "").lower()
        if ".m3u8" in u.lower() or stype == "hls":
            add_src(f"{name} (HLS)", f"/api/hls-proxy?url={urllib.parse.quote(u, safe='')}", "hls")
        elif ".mp4" in u.lower() or stype == "mp4":
            add_src(f"{name} (MP4)", u, "mp4")
        elif u:
            add_src(f"{name} (Embed)", u, "embed")

    # 3) Storage playback URL if episode is storage-backed
    if ep.get("isStorage"):
        try:
            _ps, pb = api_get(f"/storage/episodes/{urllib.parse.quote(ep_id)}/playback-url", timeout=10)
            pb_data = pb.get("data") or {}
            pb_url = pb_data.get("url") or pb_data.get("playbackUrl") or ""
            if pb_url:
                kind = "hls" if ".m3u8" in pb_url.lower() else "mp4"
                add_src("Storage Direct", pb_url, kind)
        except Exception:
            pass

    return {
        "http_status": st,
        "id": ep.get("_id") or ep_id,
        "number": ep.get("number"),
        "title": ep.get("title") or f"الحلقة {ep.get('number', '')}",
        "sources_count": len(sources),
        "sources": sources,
    }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>AnimeTom.live Live Tester — Port 8086</title>
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.15/dist/hls.min.js"></script>
<style>
  :root {
    --bg: #010101;
    --pure: #000000;
    --surface: #1B1B1B;
    --gold: #D6A85F;
    --text: #F5F5F5;
    --muted: #A0A0A0;
    --border: #303030;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: var(--pure);
    border-bottom: 1px solid var(--border);
    padding: 14px 18px;
    display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
  }
  .brand { font-size: 18px; font-weight: 700; color: var(--gold); }
  .sub { font-size: 12px; color: var(--muted); }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .tab {
    background: var(--surface); color: var(--text);
    border: 1px solid var(--border); border-radius: 10px;
    padding: 8px 13px; cursor: pointer; font-size: 13px;
  }
  .tab.active { background: var(--gold); color: #000; border-color: var(--gold); font-weight: 700; }
  input {
    background: var(--surface); color: var(--text);
    border: 1px solid var(--border); border-radius: 10px;
    padding: 8px 12px; font-size: 13px; min-width: 190px;
  }
  .btn {
    background: var(--gold); color: #000; border: none; border-radius: 10px;
    padding: 8px 14px; font-weight: 700; cursor: pointer; font-size: 13px;
  }
  .btn-sec {
    background: var(--surface); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; padding: 8px 12px; cursor: pointer; font-size: 13px;
  }
  main { max-width: 1280px; margin: 0 auto; padding: 18px; }
  .status {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 12px; padding: 10px 14px; margin-bottom: 16px;
    font-size: 13px; color: var(--muted);
    display: flex; flex-wrap: wrap; gap: 10px; justify-content: space-between;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(155px, 1fr));
    gap: 14px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 12px; overflow: hidden; cursor: pointer;
    transition: border-color .15s, transform .15s;
  }
  .card:hover { border-color: var(--gold); transform: translateY(-2px); }
  .card img { width: 100%; aspect-ratio: 2/3; object-fit: cover; display: block; background: #000; }
  .card-body { padding: 10px; }
  .meta-row { display: flex; justify-content: space-between; gap: 6px; margin-bottom: 6px; font-size: 11px; color: var(--gold); }
  .title {
    font-size: 13px; font-weight: 600; line-height: 1.35;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }
  .player-wrap {
    display: none;
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 16px; padding: 16px; margin-bottom: 20px;
  }
  .player-wrap.open { display: block; }
  video, iframe.embed-player {
    width: 100%; max-height: 520px; aspect-ratio: 16/9;
    background: #000; border-radius: 12px; border: 1px solid var(--border);
  }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .chip {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 11px; font-size: 12px; cursor: pointer;
  }
  .chip.active, .chip:hover { border-color: var(--gold); color: var(--gold); }
  .ep-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; max-height: 180px; overflow-y: auto; }
  .pager { display: flex; gap: 10px; justify-content: center; margin-top: 20px; }
</style>
</head>
<body>
<header>
  <div>
    <div class="brand">AnimeTom.live — مشغّل الاختبار المباشر (REST + HLS)</div>
    <div class="sub">Local Python Server · Port 8086 · api.animetom.live</div>
  </div>
  <div class="controls">
    <button class="tab active" data-tab="all">الكل</button>
    <button class="tab" data-tab="TV">مسلسلات</button>
    <button class="tab" data-tab="Movie">أفلام</button>
    <button class="tab" data-tab="latest">أحدث الحلقات</button>
    <input id="searchInput" placeholder="ابحث عن أي أنمي..." onkeydown="if(event.key==='Enter') doSearch()" />
    <button class="btn" onclick="doSearch()">بحث</button>
  </div>
</header>

<main>
  <div class="status">
    <span id="statusText">جاري تحميل الكتالوج...</span>
    <span id="pageInfo">صفحة 1</span>
  </div>

  <section id="playerWrap" class="player-wrap">
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:10px;">
      <div>
        <strong id="playerTitle" style="color:var(--gold);font-size:16px;"></strong>
        <div id="playerMeta" style="font-size:12px;color:var(--muted);margin-top:4px;line-height:1.5;"></div>
      </div>
      <button class="btn-sec" onclick="closePlayer()">إغلاق</button>
    </div>

    <video id="videoEl" controls playsinline></video>
    <iframe id="iframeEl" class="embed-player" style="display:none" allowfullscreen></iframe>

    <div id="serverChips" class="chips"></div>
    <div id="streamInfo" style="margin-top:8px;font-size:12px;color:var(--muted);word-break:break-all;"></div>

    <div style="margin-top:14px;font-size:13px;color:var(--gold);font-weight:700;">الحلقات:</div>
    <div id="epList" class="ep-list"></div>
  </section>

  <div id="grid" class="grid"></div>
  <div class="pager">
    <button class="btn-sec" onclick="changePage(-1)">السابق</button>
    <button class="btn-sec" onclick="changePage(1)">التالي</button>
  </div>
</main>

<script>
let state = { tab: "all", page: 1, search: "" };
let hlsInstance = null;

async function loadCatalog() {
  document.getElementById("statusText").textContent = "جاري جلب البيانات من api.animetom.live...";
  document.getElementById("pageInfo").textContent = state.search ? `نتائج: ${state.search}` : `صفحة ${state.page}`;
  try {
    let url = `/api/catalog?tab=${encodeURIComponent(state.tab)}&page=${state.page}`;
    if (state.search) url = `/api/search?q=${encodeURIComponent(state.search)}`;
    const r = await fetch(url);
    const d = await r.json();
    const items = d.items || [];
    const total = d.total != null ? ` من أصل ${d.total}` : "";
    document.getElementById("statusText").textContent = `تم جلب ${items.length} عنصر${total} (HTTP ${d.http_status || 200})`;
    renderGrid(items);
  } catch (e) {
    document.getElementById("statusText").textContent = "خطأ: " + e.message;
  }
}

function renderGrid(items) {
  document.getElementById("grid").innerHTML = items.map(a => `
    <div class="card" onclick="openAnime('${encodeURIComponent(a.id)}', '${encodeURIComponent(a.episodeId || '')}')">
      <img src="${a.poster}" loading="lazy" alt="" />
      <div class="card-body">
        <div class="meta-row">
          <span>${escapeHtml(a.type === "Movie" ? "فيلم" : (a.type || "أنمي"))}</span>
          <span>${a.rating ? "★ " + a.rating : (a.year || "")}</span>
        </div>
        <div class="title">${escapeHtml(a.title || a.titleEn)}</div>
      </div>
    </div>
  `).join("");
}

function doSearch() {
  state.search = document.getElementById("searchInput").value.trim();
  state.page = 1;
  loadCatalog();
}

function changePage(delta) {
  if (state.search) return;
  const next = state.page + delta;
  if (next < 1) return;
  state.page = next;
  loadCatalog();
}

async function openAnime(encId, encEpId) {
  const id = decodeURIComponent(encId);
  const directEpId = decodeURIComponent(encEpId || "");
  const wrap = document.getElementById("playerWrap");
  wrap.classList.add("open");
  wrap.scrollIntoView({ behavior: "smooth" });
  document.getElementById("playerTitle").textContent = "جاري التحميل...";
  document.getElementById("playerMeta").textContent = "";
  document.getElementById("serverChips").innerHTML = "";
  document.getElementById("epList").innerHTML = "";
  document.getElementById("streamInfo").textContent = "";

  try {
    const r = await fetch(`/api/anime?id=${encodeURIComponent(id)}`);
    const d = await r.json();
    if (d.error) throw new Error(d.error);
    const a = d.anime || {};
    const eps = d.episodes || [];
    document.getElementById("playerTitle").textContent = a.title || a.titleEn || id;
    document.getElementById("playerMeta").textContent =
      `${a.type || ""} · ${a.year || ""} · ${eps.length} حلقة — ${(a.description || "").slice(0, 200)}`;

    const targetEp = directEpId ? eps.find(x => x.id === directEpId) || eps[0] : eps[0];
    document.getElementById("epList").innerHTML = eps.map(ep => {
      const act = targetEp && ep.id === targetEp.id ? "active" : "";
      return `<button class="chip ${act}" onclick="playEpisode('${encodeURIComponent(ep.id)}','${escapeHtml(ep.title)}', this)">${escapeHtml(ep.title)}</button>`;
    }).join("");

    if (targetEp) {
      playEpisode(encodeURIComponent(targetEp.id), targetEp.title);
    } else {
      document.getElementById("streamInfo").textContent = "لا توجد حلقات منشورة لهذا العمل حالياً.";
    }
  } catch (e) {
    document.getElementById("playerMeta").textContent = "خطأ: " + e.message;
  }
}

async function playEpisode(encEpId, title, btn) {
  if (btn) {
    document.querySelectorAll("#epList .chip").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
  }
  const epId = decodeURIComponent(encEpId);
  document.getElementById("streamInfo").textContent = `جاري جلب سيرفرات ${title}...`;
  document.getElementById("serverChips").innerHTML = "";
  try {
    const r = await fetch(`/api/episode?id=${encodeURIComponent(epId)}`);
    const d = await r.json();
    const sources = d.sources || [];
    const box = document.getElementById("serverChips");
    sources.forEach((s, i) => {
      const b = document.createElement("button");
      b.className = "chip" + (i === 0 ? " active" : "");
      b.textContent = s.label;
      b.onclick = () => {
        document.querySelectorAll("#serverChips .chip").forEach(x => x.classList.remove("active"));
        b.classList.add("active");
        mountSource(s);
      };
      box.appendChild(b);
      if (i === 0) mountSource(s);
    });
    if (!sources.length) {
      document.getElementById("streamInfo").textContent = "لم يتم العثور على سيرفر تشغيل لهذه الحلقة.";
    }
  } catch (e) {
    document.getElementById("streamInfo").textContent = "خطأ: " + e.message;
  }
}

function mountSource(src) {
  const v = document.getElementById("videoEl");
  const f = document.getElementById("iframeEl");
  if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }

  if (src.kind === "embed") {
    v.pause(); v.removeAttribute("src"); v.style.display = "none";
    f.style.display = "block";
    f.src = src.url;
  } else {
    f.style.display = "none"; f.src = "about:blank";
    v.style.display = "block";
    if (src.kind === "hls" && window.Hls && Hls.isSupported()) {
      hlsInstance = new Hls();
      hlsInstance.loadSource(src.url);
      hlsInstance.attachMedia(v);
      hlsInstance.on(Hls.Events.MANIFEST_PARSED, () => v.play().catch(() => {}));
    } else {
      v.src = src.url;
      v.play().catch(() => {});
    }
  }
  document.getElementById("streamInfo").textContent = `السيرفر النشط (${src.label}): ${src.url}`;
}

function closePlayer() {
  if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }
  const v = document.getElementById("videoEl");
  const f = document.getElementById("iframeEl");
  v.pause(); v.removeAttribute("src");
  f.src = "about:blank";
  document.getElementById("playerWrap").classList.remove("open");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

document.querySelectorAll(".tab").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    state.tab = btn.dataset.tab;
    state.search = "";
    document.getElementById("searchInput").value = "";
    state.page = 1;
    loadCatalog();
  };
});

loadCatalog();
</script>
</body>
</html>
"""


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[AnimeTom-Test] " + (fmt % args) + "\n")

    def _send_json(self, payload, status=200):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html_str, status=200):
        raw = html_str.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path in ("/", "/index.html"):
            return self._send_html(HTML_PAGE)

        if parsed.path == "/api/catalog":
            tab = (qs.get("tab") or ["all"])[0]
            page = max(1, int((qs.get("page") or ["1"])[0]))
            try:
                if tab == "latest":
                    st, data = api_get("/anime/latest-episodes", {"limit": 24, "page": page})
                    raw_eps = data.get("data") or []
                    items = []
                    for ep in raw_eps:
                        an = ep.get("anime") or ep.get("animeId") or {}
                        if not isinstance(an, dict):
                            continue
                        norm = normalize_anime(an)
                        norm["episodeId"] = ep.get("_id") or ""
                        norm["title"] = f"{norm['title']} — حلقة {ep.get('number', '')}"
                        items.append(norm)
                    return self._send_json({"http_status": st, "items": items})

                params = {"limit": 24, "page": page}
                if tab in ("TV", "Movie"):
                    params["type"] = tab
                st, data = api_get("/anime", params)
                items = [normalize_anime(a) for a in (data.get("data") or [])]
                total = (data.get("pagination") or {}).get("totalResults")
                return self._send_json({"http_status": st, "total": total, "items": items})
            except Exception as e:
                return self._send_json({"error": str(e), "items": []}, status=502)

        if parsed.path == "/api/search":
            q = (qs.get("q") or [""])[0].strip()
            if not q:
                return self._send_json({"items": []})
            try:
                st, data = api_get("/anime/search", {"q": q})
                items = [normalize_anime(a) for a in (data.get("data") or [])]
                return self._send_json({"http_status": st, "total": len(items), "items": items})
            except Exception as e:
                return self._send_json({"error": str(e), "items": []}, status=502)

        if parsed.path == "/api/anime":
            aid = (qs.get("id") or [""])[0].strip()
            if not aid:
                return self._send_json({"error": "missing id"}, status=400)
            try:
                st, a_res = api_get(f"/anime/{urllib.parse.quote(aid)}")
                _es, e_res = api_get(f"/anime/{urllib.parse.quote(aid)}/all-episodes")
                eps = [
                    {
                        "id": ep.get("_id") or "",
                        "number": ep.get("number"),
                        "title": ep.get("title") or f"الحلقة {ep.get('number', '')}",
                    }
                    for ep in (e_res.get("data") or [])
                ]
                raw_data = a_res.get("data") or {}
                anime_obj = raw_data.get("anime") if isinstance(raw_data, dict) and "anime" in raw_data else raw_data
                return self._send_json(
                    {"http_status": st, "anime": normalize_anime(anime_obj or {}), "episodes": eps}
                )
            except Exception as e:
                return self._send_json({"error": str(e)}, status=502)

        if parsed.path == "/api/episode":
            eid = (qs.get("id") or [""])[0].strip()
            if not eid:
                return self._send_json({"error": "missing id"}, status=400)
            try:
                return self._send_json(fetch_episode_playback(eid))
            except Exception as e:
                return self._send_json({"error": str(e)}, status=502)

        if parsed.path == "/api/hls-proxy":
            target = (qs.get("url") or [""])[0].strip()
            if not target.startswith(("https://api.animetom.live/", "https://animetom.")):
                return self._send_json({"error": "disallowed proxy url"}, status=400)
            try:
                req = urllib.request.Request(
                    target,
                    headers={
                        "User-Agent": UA,
                        "Origin": "https://animetom.live",
                        "Referer": "https://animetom.live/",
                    },
                )
                with urllib.request.urlopen(req, timeout=20) as r:
                    ct = r.headers.get("Content-Type") or "application/octet-stream"
                    raw = r.read()
                if "mpegurl" in ct.lower() or ".m3u8" in target.lower() or raw.startswith(b"#EXTM3U"):
                    text = raw.decode("utf-8", "ignore")
                    rewritten_lines = []
                    for line in text.splitlines():
                        s = line.strip()
                        if s and not s.startswith("#") and s.startswith("http"):
                            rewritten_lines.append(
                                "/api/hls-proxy?url=" + urllib.parse.quote(s, safe="")
                            )
                        else:
                            rewritten_lines.append(line)
                    out = ("\n".join(rewritten_lines) + "\n").encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.apple.mpegurl; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            except Exception as e:
                return self._send_json({"error": str(e)}, status=502)

        return self._send_json({"error": "not found"}, status=404)


if __name__ == "__main__":
    srv = ReusableServer((HOST, PORT), Handler)
    print(f"AnimeTom test server listening on http://127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
