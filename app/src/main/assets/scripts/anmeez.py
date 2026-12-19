#!/usr/bin/env python3
"""
AnimeSlayer.to Local Test Server (Port 8082)
Pure Python stdlib (no external packages required).
Fetches anime catalog, full episode lists, resolves sec.php servers,
extracts direct MP4/HLS video URLs, and plays them in an HTML5 player UI.
"""

import base64
import html as html_lib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8082
BASE_URL = "https://animeslayer.to"
XOR_STREAM_KEY = "AQWXZSCED@@POIUYTRR159"
XOR_HREF_KEY = "asxwqa147"
UA = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)


def xor_b64_decode(encoded: str, key: str) -> str:
    try:
        raw = base64.b64decode(encoded)
        return "".join(chr(b ^ ord(key[i % len(key)])) for i, b in enumerate(raw))
    except Exception:
        return ""


def fetch_text(url: str, referer: str = BASE_URL + "/", timeout: int = 15):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": referer,
            "Accept": "text/html,application/xhtml+xml,application/json,*/*;q=0.8",
            "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, dict(r.headers), r.read().decode("utf-8", "ignore")


def parse_home_catalog():
    status, _h, body = fetch_text(BASE_URL + "/")
    matches = re.findall(
        r'<a[^>]+href=["\'](?:https://animeslayer\.to)?/title/([^"\'#?]+)["\'][^>]*>(.*?)</a>',
        body,
        re.S,
    )
    items = []
    seen = set()
    for slug, inner in matches:
        slug = slug.strip()
        if not slug or slug in seen:
            continue
        img_m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', inner)
        alt_m = re.search(r'alt=["\']([^"\']+)["\']', inner)
        txt = " ".join(re.sub(r"<[^>]+>", " ", inner).split())
        txt = re.sub(r"^(?:TV|Movie|OVA|ONA|Special)\s+", "", txt, flags=re.I).strip()
        title = ""
        if alt_m and alt_m.group(1).strip():
            title = re.sub(r"\s+on\s+Anime\s+Slayer$", "", alt_m.group(1), flags=re.I).strip()
        if not title:
            title = txt or slug.replace("-", " ")
        title = html_lib.unescape(title)
        poster = html_lib.unescape(img_m.group(1)).strip() if img_m else ""
        if poster.startswith("https://serveproxy.com/?url="):
            poster = poster.split("?url=", 1)[1]
        seen.add(slug)
        items.append(
            {
                "slug": slug,
                "title": title,
                "poster": poster,
                "url": f"{BASE_URL}/title/{slug}",
            }
        )
    return {"http_status": status, "count": len(items), "items": items}


def parse_episode_page(slug: str):
    ep_url = f"{BASE_URL}/e/{urllib.parse.quote(slug)}"
    status, _h, body = fetch_text(ep_url, referer=f"{BASE_URL}/title/{slug}")

    title_m = re.search(r"<title>(.*?)</title>", body, re.S)
    title = html_lib.unescape(title_m.group(1)).strip() if title_m else slug
    title = re.sub(r"\s*[-|—]\s*Anime\s*Slayer.*$", "", title, flags=re.I).strip()

    # Extract sec.php parameters
    name_m = re.search(r'const\s+name\s*=\s*"([^"]+)"', body)
    eng_m = re.search(r'const\s+eng\s*=\s*"([^"]*)"', body)
    bool_m = re.search(r'const\s+bool\s*=\s*([0-9]+|"[^"]*")', body)
    mwsem_m = re.search(r'const\s+mwsem\s*=\s*"([^"]*)"', body)
    sec_m = re.search(r'const\s+secUrl\s*=\s*"([^"]+)"', body)

    sec_params = {
        "name": name_m.group(1) if name_m else "",
        "eng": eng_m.group(1) if eng_m else "none",
        "bool": (bool_m.group(1).strip('"') if bool_m else "0"),
        "mwsem": mwsem_m.group(1) if mwsem_m else "",
        "secUrl": sec_m.group(1) if sec_m else "/api/v1/sec.php",
    }

    # Parse episodesData JS array
    episodes = []
    arr_m = re.search(r"const\s+episodesData\s*=\s*\[(.*?)\];", body, re.S)
    if arr_m:
        chunk = arr_m.group(1)
        for obj in re.finditer(r"\{([^{}]+)\}", chunk):
            o = obj.group(1)
            eid = re.search(r'id:\s*"([^"]*)"', o)
            etit = re.search(r'title:\s*"([^"]*)"', o)
            ew = re.search(r'watchUrl:\s*"([^"]*)"', o)
            eth = re.search(r'thumbnail:\s*"([^"]*)"', o)
            if ew:
                thumb = eth.group(1) if eth else ""
                if thumb.startswith("https://serveproxy.com/?url="):
                    thumb = thumb.split("?url=", 1)[1]
                episodes.append(
                    {
                        "id": eid.group(1) if eid else "",
                        "title": html_lib.unescape(etit.group(1)) if etit else f"الحلقة {eid.group(1) if eid else ''}",
                        "pe": ew.group(1),
                        "thumb": thumb,
                    }
                )

    poster = episodes[0]["thumb"] if episodes and episodes[0].get("thumb") else ""
    return {
        "http_status": status,
        "slug": slug,
        "title": title,
        "poster": poster,
        "sec_params": sec_params,
        "episodes_count": len(episodes),
        "episodes": episodes[:250],
    }


def resolve_stream(slug: str, pe: str, name: str, eng: str, bool_v: str, mwsem: str, sec_url: str):
    if not sec_url.startswith("http"):
        sec_url = BASE_URL + (sec_url if sec_url.startswith("/") else "/" + sec_url)
    qs = urllib.parse.urlencode(
        {"name": name, "eng": eng, "pe": pe, "bool": bool_v, "mwsem": mwsem}
    )
    api_url = f"{sec_url}?{qs}"
    ep_ref = f"{BASE_URL}/e/{urllib.parse.quote(slug)}"
    st, _h, raw = fetch_text(api_url, referer=ep_ref)
    data = json.loads(raw)

    servers_out = []
    direct_videos = []
    raw_servers = data.get("servers") or {}
    auto_key = data.get("auto")

    for srv_key, enc_val in raw_servers.items():
        if not enc_val:
            continue
        embed_url = xor_b64_decode(enc_val, XOR_STREAM_KEY)
        if not embed_url.startswith("http"):
            continue
        srv_entry = {
            "server": srv_key,
            "is_auto": srv_key == auto_key,
            "embed_url": embed_url,
            "direct_sources": [],
        }
        # If hosted on animeslayer.to/assets/player/*, extract direct MP4/M3U8 sources
        if "animeslayer.to/assets/player/" in embed_url:
            try:
                _ps, _ph, phtml = fetch_text(embed_url, referer=ep_ref, timeout=12)
                for m in re.finditer(
                    r"src:\s*'([^']+)'[^}]*?type:\s*'([^']*)'[^}]*?label:\s*'([^']*)'",
                    phtml,
                    re.S,
                ):
                    vurl, vtype, vlabel = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
                    if vurl.startswith("http"):
                        src_obj = {
                            "server": srv_key,
                            "quality": vlabel or "HD",
                            "type": vtype or "video/mp4",
                            "url": vurl,
                        }
                        srv_entry["direct_sources"].append(src_obj)
                        direct_videos.append(src_obj)
            except Exception as e:
                srv_entry["extract_error"] = str(e)
        servers_out.append(srv_entry)

    return {
        "http_status": st,
        "slug": slug,
        "pe": pe,
        "auto": auto_key,
        "servers_count": len(servers_out),
        "direct_count": len(direct_videos),
        "direct_videos": direct_videos,
        "servers": servers_out,
    }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>AnimeSlayer.to Live Tester — Port 8082</title>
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
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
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
  .title { font-size: 13px; font-weight: 600; line-height: 1.35; }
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
  .ep-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; max-height: 170px; overflow-y: auto; }
</style>
</head>
<body>
<header>
  <div>
    <div class="brand">AnimeSlayer.to — مشغّل الاختبار المباشر</div>
    <div class="sub">Local Python Server · Port 8082 · تشغيل MP4 مباشر + Embed</div>
  </div>
  <div class="controls">
    <input id="slugInput" placeholder="افتح أي أنمي بالاسم مثل: Naruto أو One-Piece" />
    <button class="btn" onclick="openByInput()">فتح وتشغيل</button>
    <input id="filterInput" placeholder="فلترة القائمة..." oninput="renderGrid()" />
  </div>
</header>

<main>
  <div class="status">
    <span id="statusText">جاري تحميل قائمة الأنمي من animeslayer.to...</span>
    <span>البث المباشر: <code>sec.php → MP4 / Embed</code></span>
  </div>

  <section id="playerWrap" class="player-wrap">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;">
      <div>
        <strong id="playerTitle" style="color:var(--gold);font-size:16px;"></strong>
        <div id="playerMeta" style="font-size:12px;color:var(--muted);margin-top:2px;"></div>
      </div>
      <button class="btn-sec" onclick="closePlayer()">إغلاق المشغل</button>
    </div>

    <video id="videoEl" controls playsinline></video>
    <iframe id="iframeEl" class="embed-player" style="display:none" allowfullscreen></iframe>

    <div id="serverChips" class="chips"></div>
    <div id="streamInfo" style="margin-top:8px;font-size:12px;color:var(--muted);word-break:break-all;"></div>

    <div style="margin-top:14px;font-size:13px;color:var(--gold);font-weight:700;">الحلقات:</div>
    <div id="epList" class="ep-list"></div>
  </section>

  <div id="grid" class="grid"></div>
</main>

<script>
let catalog = [];
let currentAnime = null;

async function loadHome() {
  try {
    const r = await fetch("/api/catalog");
    const d = await r.json();
    catalog = d.items || [];
    document.getElementById("statusText").textContent =
      `تم جلب ${catalog.length} أنمي من الصفحة الرئيسية (HTTP ${d.http_status})`;
    renderGrid();
  } catch (e) {
    document.getElementById("statusText").textContent = "خطأ: " + e.message;
  }
}

function renderGrid() {
  const q = document.getElementById("filterInput").value.trim().toLowerCase();
  const list = q ? catalog.filter(x => x.title.toLowerCase().includes(q) || x.slug.toLowerCase().includes(q)) : catalog;
  document.getElementById("grid").innerHTML = list.map(item => `
    <div class="card" onclick="openAnime('${encodeURIComponent(item.slug)}')">
      ${item.poster
        ? `<img src="${item.poster}" loading="lazy" alt="" />`
        : `<div style="aspect-ratio:2/3;background:#000;display:flex;align-items:center;justify-content:center;color:var(--gold);font-size:12px;padding:8px;text-align:center;">${escapeHtml(item.title)}</div>`}
      <div class="card-body"><div class="title">${escapeHtml(item.title)}</div></div>
    </div>
  `).join("");
}

function openByInput() {
  const raw = document.getElementById("slugInput").value.trim();
  if (!raw) return;
  const slug = raw.replace(/\s+/g, "-");
  openAnime(encodeURIComponent(slug));
}

async function openAnime(encSlug) {
  const slug = decodeURIComponent(encSlug);
  const wrap = document.getElementById("playerWrap");
  wrap.classList.add("open");
  wrap.scrollIntoView({ behavior: "smooth" });
  document.getElementById("playerTitle").textContent = slug;
  document.getElementById("playerMeta").textContent = "جاري جلب الحلقات...";
  document.getElementById("serverChips").innerHTML = "";
  document.getElementById("epList").innerHTML = "";
  document.getElementById("streamInfo").textContent = "";

  try {
    const r = await fetch(`/api/episodes?slug=${encodeURIComponent(slug)}`);
    const d = await r.json();
    if (d.error) throw new Error(d.error);
    currentAnime = d;
    document.getElementById("playerTitle").textContent = d.title || slug;
    document.getElementById("playerMeta").textContent = `إجمالي الحلقات: ${d.episodes_count}`;
    document.getElementById("epList").innerHTML = (d.episodes || []).map((ep, idx) =>
      `<button class="chip ${idx===0?'active':''}" onclick="playEpisode('${encodeURIComponent(ep.pe)}','${escapeHtml(ep.title)}', this)">${escapeHtml(ep.title)}</button>`
    ).join("");
    if (d.episodes && d.episodes.length) {
      playEpisode(encodeURIComponent(d.episodes[0].pe), d.episodes[0].title);
    } else {
      document.getElementById("streamInfo").textContent = "لم يتم العثور على حلقات لهذا الاسم.";
    }
  } catch (e) {
    document.getElementById("playerMeta").textContent = "تعذر جلب الحلقات: " + e.message;
  }
}

async function playEpisode(encPe, epTitle, btn) {
  if (btn) {
    document.querySelectorAll("#epList .chip").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
  }
  const pe = decodeURIComponent(encPe);
  const sp = currentAnime.sec_params || {};
  document.getElementById("streamInfo").textContent = `جاري استخراج سيرفرات ${epTitle}...`;
  document.getElementById("serverChips").innerHTML = "";

  const qs = new URLSearchParams({
    slug: currentAnime.slug,
    pe,
    name: sp.name || "",
    eng: sp.eng || "none",
    bool: sp.bool || "0",
    mwsem: sp.mwsem || "",
    secUrl: sp.secUrl || "/api/v1/sec.php"
  });
  try {
    const r = await fetch(`/api/stream?${qs.toString()}`);
    const d = await r.json();
    if (d.error) throw new Error(d.error);

    const chips = [];
    (d.direct_videos || []).forEach((v, i) => {
      chips.push({
        label: `MP4 مباشر ${v.quality} (${v.server})`,
        mode: "video",
        url: v.url,
        active: i === 0
      });
    });
    (d.servers || []).forEach((s) => {
      chips.push({
        label: `Embed (${s.server})`,
        mode: "iframe",
        url: s.embed_url,
        active: chips.length === 0
      });
    });

    const box = document.getElementById("serverChips");
    box.innerHTML = "";
    chips.forEach((c, idx) => {
      const b = document.createElement("button");
      b.className = "chip" + (c.active ? " active" : "");
      b.textContent = c.label;
      b.onclick = () => {
        document.querySelectorAll("#serverChips .chip").forEach(x => x.classList.remove("active"));
        b.classList.add("active");
        mountSource(c);
      };
      box.appendChild(b);
      if (c.active) mountSource(c);
    });

    if (!chips.length) {
      document.getElementById("streamInfo").textContent = "لا توجد سيرفرات متاحة لهذه الحلقة.";
    }
  } catch (e) {
    document.getElementById("streamInfo").textContent = "خطأ في جلب السيرفرات: " + e.message;
  }
}

function mountSource(src) {
  const v = document.getElementById("videoEl");
  const f = document.getElementById("iframeEl");
  if (src.mode === "video") {
    f.style.display = "none"; f.src = "about:blank";
    v.style.display = "block";
    v.src = src.url;
    v.play().catch(() => {});
  } else {
    v.pause(); v.removeAttribute("src"); v.style.display = "none";
    f.style.display = "block";
    f.src = src.url;
  }
  document.getElementById("streamInfo").textContent = `السيرفر النشط (${src.label}): ${src.url}`;
}

function closePlayer() {
  const v = document.getElementById("videoEl");
  const f = document.getElementById("iframeEl");
  v.pause(); v.removeAttribute("src");
  f.src = "about:blank";
  document.getElementById("playerWrap").classList.remove("open");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

loadHome();
</script>
</body>
</html>
"""


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[AnimeSlayer-Test] " + (fmt % args) + "\n")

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
            try:
                return self._send_json(parse_home_catalog())
            except Exception as e:
                return self._send_json({"error": str(e), "items": []}, status=502)

        if parsed.path == "/api/episodes":
            slug = (qs.get("slug") or [""])[0].strip()
            if not slug:
                return self._send_json({"error": "missing slug"}, status=400)
            try:
                return self._send_json(parse_episode_page(slug))
            except Exception as e:
                return self._send_json({"error": str(e)}, status=502)

        if parsed.path == "/api/stream":
            slug = (qs.get("slug") or [""])[0].strip()
            pe = (qs.get("pe") or ["a"])[0].strip()
            name = (qs.get("name") or [""])[0].strip()
            eng = (qs.get("eng") or ["none"])[0].strip()
            bool_v = (qs.get("bool") or ["0"])[0].strip()
            mwsem = (qs.get("mwsem") or [""])[0].strip()
            sec_url = (qs.get("secUrl") or ["/api/v1/sec.php"])[0].strip()
            if not slug or not name:
                return self._send_json({"error": "missing slug or name"}, status=400)
            try:
                return self._send_json(resolve_stream(slug, pe, name, eng, bool_v, mwsem, sec_url))
            except Exception as e:
                return self._send_json({"error": str(e)}, status=502)

        return self._send_json({"error": "not found"}, status=404)


if __name__ == "__main__":
    srv = ReusableServer((HOST, PORT), Handler)
    print(f"AnimeSlayer test server listening on http://127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
