# ============================================================
#  Shooflive RED CYAN - نسخة كاملة
#  ألوان: أحمر + سماوي | نسخ بضغطة | أفلام + مسلسلات
#  التشغيل: python shoof_red.py
#  افتح:    http://127.0.0.1:8080
# ============================================================

import html
import http.server
import json
import re
import socketserver
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

BASE = "https://shooflive.watch"
API = f"{BASE}/wp-json/wp/v2"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# ---------------- كاش ----------------
_CACHE = OrderedDict()
_CACHE_TTL = 900

def cache_get(k):
    if k in _CACHE:
        v, t = _CACHE[k]
        if time.time() - t < _CACHE_TTL:
            return v
        del _CACHE[k]
    return None

def cache_set(k, v):
    _CACHE[k] = (v, time.time())
    if len(_CACHE) > 400:
        _CACHE.popitem(last=False)

# ---------------- جلب ----------------
def fetch_text(url, referer=f"{BASE}/", timeout=25):
    c = cache_get("t:" + url)
    if c: return c
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": referer,
                "Accept": "text/html,application/json,*/*;q=0.8",
                "Accept-Language": "ar,en;q=0.9",
            })
            data = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")
            cache_set("t:" + url, data)
            return data
        except Exception as e:
            last = e
            time.sleep(0.3)
    raise last

def fetch_json(url):
    c = cache_get("j:" + url)
    if c: return c
    data = json.loads(fetch_text(url))
    cache_set("j:" + url, data)
    return data

# ============================================================
#  أنماط السيرفرات (نفس aloytv + إضافات)
# ============================================================
EMBED_PATTERNS = {
    "ok.ru":       r"ok\.ru/videoembed/(\d+)",
    "vk.com":      r"vk\.com/video_ext\.php\?oid=(-?\d+)&id=(\d+)",
    "dailymotion": r"dailymotion\.com/(?:embed/)?video/([a-zA-Z0-9]+)",
    "youtube":     r"(?:youtube\.com/embed/|youtu\.be/|youtube\.com/watch\?v=)([a-zA-Z0-9_-]{11})",
    "vimeo":       r"vimeo\.com/(?:video/)?(\d+)",
    "streamtape":  r"streamtape\.com/(?:e|v)/([a-zA-Z0-9]+)",
    "doodstream":  r"dood\.(?:so|watch|stream|sh|pm|ws)/(?:e|d)/([a-zA-Z0-9]+)",
    "mixdrop":     r"mixdrop\.(?:co|to|ch|bi)/([a-zA-Z0-9]+)",
    "mp4upload":   r"mp4upload\.com/(?:embed-)?([a-zA-Z0-9]+)",
    "filemoon":    r"filemoon\.(?:sx|to)/(?:e/)?([a-zA-Z0-9]+)",
    "voe":         r"voe\.(?:sx|com)/([a-zA-Z0-9]+)",
    "streamwish":  r"streamwish\.(?:com|to)/(?:e/)?([a-zA-Z0-9]+)",
    "vidhide":     r"vidhide(?:pro|plus)?\.(?:com|net)/(?:e/)?([a-zA-Z0-9]+)",
    "lulustream":  r"lulustream\.com/(?:e/)?([a-zA-Z0-9]+)",
    "embedrise":   r"embedrise\.com/([a-zA-Z0-9]+)",
    "hglink":      r"hglink\.to/(?:e/)?([a-zA-Z0-9]+)",
    "sendvid":     r"sendvid\.com/([a-zA-Z0-9]+)",
    "upstream":    r"upstream\.to/(?:e/)?([a-zA-Z0-9]+)",
}

SKIP_HOSTS = [
    "shooflive.watch", "shooflive.net", "fonts.", "api.w.org", "wp-statistics",
    "bvtpk.com", "tagivi.com", "static.cloudflareinsights", "googleapis.com",
    "gstatic.com", "google-analytics", "googletagmanager", "facebook",
    "twitter", "t.me", "telegram", "whatsapp", "cdn.jsdelivr",
    "cdn.plyr.io", "jquery", "w.org", "wp.com", "gravatar", "googlesyndication",
    "doubleclick", "adsystem"
]

def extract_iframes(text):
    if not text: return []
    iframes = re.findall(r'<iframe[^>]+src=["\']([^"\']+)["\']', text, re.I)
    data_urls = re.findall(r'data-(?:src|url|video|iframe|link|embed)=["\']([^"\']+)["\']', text, re.I)
    all_urls = re.findall(r'https?://[^\s"\'<>\\]+', text)
    out = []
    for u in iframes + data_urls + all_urls:
        u = html.unescape(u).strip()
        if not u or u in out: continue
        if any(s in u for s in SKIP_HOSTS): continue
        if not u.startswith("http"): continue
        out.append(u)
    return out

# ---------------- استخراج MP4 ----------------
def try_ok_ru(url):
    try:
        t = fetch_text(url, referer=url)
        m = re.search(r'data-options="([^"]+)"', t)
        if not m: return None
        d = json.loads(html.unescape(m.group(1)))
        meta = d.get("flashvars", {}).get("metadata")
        if isinstance(meta, str): meta = json.loads(meta)
        if not isinstance(meta, dict): return None
        mp4 = [{"quality": v.get("name", "mp4"), "url": v.get("url")}
               for v in meta.get("videos", []) if v.get("url")]
        hls = meta.get("hlsManifestUrl", "")
        if mp4 or hls:
            return {"mp4": mp4, "hls": hls}
    except Exception:
        pass
    return None

def try_direct(url):
    try:
        t = fetch_text(url, referer=url)
        mp4 = re.findall(r'https?://[^\s"\'<>\\]+\.mp4[^\s"\'<>\\]*', t)
        m3u8 = re.findall(r'https?://[^\s"\'<>\\]+\.m3u8[^\s"\'<>\\]*', t)
        if mp4 or m3u8:
            return {"mp4": [{"quality": "auto", "url": u} for u in mp4],
                    "hls": m3u8[0] if m3u8 else ""}
    except Exception:
        pass
    return None

def try_vk(url):
    try:
        t = fetch_text(url, referer=url)
        m = re.search(r'url(\d{3,4})["\']?\s*[:=]\s*["\']([^"\']+\.mp4[^"\']*)', t)
        if m:
            return {"mp4": [{"quality": m.group(1), "url": m.group(2)}], "hls": ""}
    except Exception:
        pass
    return None

# ============================================================
#  جلب محتوى الحلقة/الفيلم واستخراج الفيديو
# ============================================================
def resolve_content(kind, slug):
    """kind: 'movies' أو 'episodes'"""
    page_url = f"{BASE}/{kind}/{slug}/"
    try:
        page_html = fetch_text(page_url)
    except Exception as e:
        return {"mode": "error", "error": str(e), "servers": [], "mp4": [], "hls": ""}

    # اجمع كل iframes/روابط
    embeds = list(dict.fromkeys(extract_iframes(page_html)))

    # صّنف
    classified = []
    for u in embeds:
        for name, pattern in EMBED_PATTERNS.items():
            if re.search(pattern, u):
                classified.append({"host": name, "url": u})
                break
        else:
            classified.append({"host": "other", "url": u})

    # جرب ok.ru ثم vk ثم مباشر
    for host in ("ok.ru", "vk.com"):
        for item in classified:
            if item["host"] != host: continue
            r = try_ok_ru(item["url"]) if host == "ok.ru" else try_vk(item["url"])
            if r and (r["mp4"] or r["hls"]):
                return {"mode": "direct", "host": host, "servers": classified, **r}

    for item in classified:
        if item["host"] in ("dailymotion", "youtube", "vimeo"): continue
        r = try_direct(item["url"])
        if r and (r["mp4"] or r["hls"]):
            return {"mode": "direct", "host": item["host"], "servers": classified, **r}

    return {"mode": "no_direct", "hls": "", "mp4": [], "servers": classified,
            "note": "لا يوجد سيرفر مباشر — استخدم قائمة السيرفرات"}

# ============================================================
#  API endpoints للـ JSON
# ============================================================
def api_list(kind, page=1, per_page=24, search="", cat=""):
    params = {"page": page, "per_page": per_page, "_embed": "wp:featuredmedia"}
    if search: params["search"] = search
    if cat: params["categories"] = cat
    qs = urllib.parse.urlencode(params)
    url = f"{API}/{kind}?{qs}"
    try:
        data = fetch_json(url)
        # X-WP-TotalPages لا يصل مع urllib، لذا نعتمد على طول البيانات
        return {"items": data, "total_pages": 1 if len(data) < per_page else 999}
    except Exception as e:
        return {"items": [], "error": str(e)}

# ============================================================
#  الواجهة (أحمر × سماوي)
# ============================================================
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Shooflive RED — مشغل مباشر</title>
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&display=swap" rel="stylesheet" />
<link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.15/dist/hls.min.js"></script>
<script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
<style>
:root{
  --bg:#0a0e14;--bg2:#0f141c;--surface:#141a24;--surface2:#1c2430;--surface3:#26303e;
  --border:rgba(255,255,255,.08);--text:#f0f4f8;--muted:#94a3b8;
  --red:#ef4444;--red2:#dc2626;--red3:#b91c1c;
  --cyan:#06b6d4;--cyan2:#0891b2;--cyan3:#22d3ee;
  --plyr-color-main:#ef4444;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{
  font-family:"Cairo",sans-serif;
  background:
    radial-gradient(900px 600px at 90% -10%, rgba(239,68,68,.15), transparent 60%),
    radial-gradient(900px 600px at -10% 110%, rgba(6,182,212,.15), transparent 60%),
    var(--bg);
  color:var(--text);min-height:100vh;
}
input,select,button{font-family:inherit}
a{color:var(--cyan);text-decoration:none}
.container{max-width:1400px;margin:0 auto;padding:18px}

.topbar{
  display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;
  padding:16px 22px;
  background:linear-gradient(135deg, rgba(239,68,68,.08), rgba(6,182,212,.08));
  border:1px solid var(--border);border-radius:18px;margin-bottom:18px;
  box-shadow:0 4px 30px rgba(239,68,68,.08);
}
.brand{display:flex;align-items:center;gap:14px}
.logo{
  width:48px;height:48px;border-radius:14px;
  background:linear-gradient(135deg,var(--red),var(--cyan));
  display:grid;place-items:center;font-weight:900;font-size:1.4rem;color:#fff;
  box-shadow:0 4px 20px rgba(239,68,68,.4);
}
.brand h1{
  font-size:1.3rem;
  background:linear-gradient(90deg,var(--red),var(--cyan3));
  -webkit-background-clip:text;-webkit-text-fill-color:transparent;font-weight:900;
}
.brand p{font-size:.78rem;color:var(--muted);margin-top:2px}

.pill{padding:5px 14px;border-radius:999px;font-size:.76rem;font-weight:700;background:var(--surface2);border:1px solid var(--border);color:var(--muted)}
.pill.red{background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.4);color:var(--red)}
.pill.cyan{background:rgba(6,182,212,.15);border-color:rgba(6,182,212,.4);color:var(--cyan3)}

.tabs{display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap}
.tab{
  padding:10px 20px;border-radius:10px;border:1px solid var(--border);
  background:var(--surface2);color:var(--muted);cursor:pointer;font-weight:800;
  font-size:.9rem;transition:.2s;
}
.tab.active{background:linear-gradient(135deg,var(--red),var(--red2));color:#fff;border-color:var(--red)}
.tab:hover{transform:translateY(-1px)}

.controls{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:20px}
.search-input{flex:1;min-width:220px;padding:12px 16px;border-radius:12px;border:1px solid var(--border);background:var(--surface);color:var(--text);outline:none;font-size:.92rem;transition:.2s}
.search-input:focus{border-color:var(--cyan);box-shadow:0 0 0 3px rgba(6,182,212,.15)}
.cat-select{padding:12px 16px;border-radius:12px;border:1px solid var(--border);background:var(--surface2);color:var(--text);font-weight:700;max-width:280px;cursor:pointer}
.btn-primary{padding:12px 26px;border-radius:12px;border:0;background:linear-gradient(135deg,var(--red),var(--red2));color:#fff;font-weight:800;cursor:pointer;font-size:.92rem;transition:.2s;box-shadow:0 4px 16px rgba(239,68,68,.3)}
.btn-primary:hover{transform:translateY(-1px)}

.player-card{display:none;background:var(--surface);border:1px solid var(--border);border-radius:18px;overflow:hidden;margin-bottom:22px;box-shadow:0 8px 40px rgba(0,0,0,.4)}
.player-card.show{display:block;animation:slideIn .35s ease}
@keyframes slideIn{from{opacity:0;transform:translateY(-12px)}to{opacity:1;transform:translateY(0)}}
.stage{position:relative;width:100%;aspect-ratio:16/9;background:#000}
.stage .plyr,.stage video,.stage iframe{width:100%;height:100%;border:0}
.plyr--video{height:100%;font-family:"Cairo",sans-serif}
.player-bar{padding:14px 18px;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;border-top:1px solid var(--border);background:var(--surface2)}
.now-title{font-size:1.05rem;font-weight:800;color:var(--text)}
.stream-info{font-size:.82rem;color:var(--muted);margin-top:4px;display:block}

.btn-ghost{background:var(--surface3);border:1px solid var(--border);color:var(--text);padding:9px 16px;border-radius:10px;font-weight:700;cursor:pointer;font-size:.85rem;transition:.2s;display:inline-flex;align-items:center;gap:6px}
.btn-ghost:hover{background:var(--red);border-color:var(--red);color:#fff}
.btn-ghost.cyan:hover{background:var(--cyan);border-color:var(--cyan);color:#0a0e14}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:16px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:16px;overflow:hidden;cursor:pointer;text-align:right;color:var(--text);padding:0;transition:.25s;position:relative}
.card:hover{transform:translateY(-5px);border-color:var(--red);box-shadow:0 12px 32px rgba(239,68,68,.25)}
.card:hover .thumb::after{opacity:1}
.thumb{width:100%;aspect-ratio:16/10;background:var(--bg2);overflow:hidden;position:relative}
.thumb img{width:100%;height:100%;object-fit:cover;display:block;transition:.3s}
.card:hover .thumb img{transform:scale(1.05)}
.thumb::after{content:"▶";position:absolute;inset:0;display:grid;place-items:center;background:rgba(239,68,68,.5);color:#fff;font-size:2rem;opacity:0;transition:.2s}
.card-body{padding:12px 14px}
.card-title{font-size:.9rem;font-weight:700;line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:38px}

.servers-box{display:none;padding:16px 18px;background:var(--bg2);border-top:1px solid var(--border)}
.servers-box.show{display:block;animation:slideIn .3s ease}
.servers-box h4{margin:0 0 14px;font-size:.95rem;background:linear-gradient(90deg,var(--red),var(--cyan));-webkit-background-clip:text;-webkit-text-fill-color:transparent;font-weight:800}
.server-row{display:flex;gap:8px;align-items:center;margin-bottom:10px;flex-wrap:wrap;padding:10px;background:var(--surface);border:1px solid var(--border);border-radius:10px;transition:.2s}
.server-row:hover{border-color:var(--cyan)}
.server-url{flex:1;min-width:220px;background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:8px 12px;font-family:monospace;font-size:.74rem;direction:ltr;text-align:left;color:var(--cyan3);word-break:break-all}
.host-tag{padding:3px 10px;border-radius:6px;font-size:.72rem;font-weight:800;background:rgba(239,68,68,.15);color:var(--red);border:1px solid rgba(239,68,68,.3)}
.copy-btn{background:linear-gradient(135deg,var(--cyan),var(--cyan2));color:#0a0e14;border:0;padding:7px 14px;border-radius:8px;font-size:.78rem;font-weight:800;cursor:pointer;transition:.2s;white-space:nowrap}
.copy-btn:hover{background:var(--cyan3);transform:scale(1.05)}
.open-btn{background:var(--surface3);color:var(--text);border:1px solid var(--border);padding:7px 14px;border-radius:8px;font-size:.78rem;font-weight:700;text-decoration:none;white-space:nowrap}
.open-btn:hover{background:var(--red);border-color:var(--red);color:#fff}

.toast{position:fixed;bottom:26px;left:50%;transform:translateX(-50%) translateY(120px);background:linear-gradient(135deg,var(--red),var(--red2));color:#fff;padding:13px 26px;border-radius:10px;font-size:.9rem;font-weight:700;transition:.35s cubic-bezier(.4,0,.2,1);z-index:999;box-shadow:0 8px 30px rgba(239,68,68,.5)}
.toast.show{transform:translateX(-50%) translateY(0)}
.toast.cyan{background:linear-gradient(135deg,var(--cyan),var(--cyan2));color:#0a0e14;box-shadow:0 8px 30px rgba(6,182,212,.5)}

::-webkit-scrollbar{width:9px}
::-webkit-scrollbar-track{background:var(--bg)}
::-webkit-scrollbar-thumb{background:linear-gradient(var(--red),var(--cyan));border-radius:5px}

.loading{display:flex;align-items:center;justify-content:center;padding:40px;gap:12px;color:var(--muted)}
.spinner{width:22px;height:22px;border:3px solid var(--surface3);border-top-color:var(--red);border-radius:50%;animation:spin .8s linear infinite;display:inline-block;vertical-align:middle}
@keyframes spin{to{transform:rotate(360deg)}}
.empty{text-align:center;padding:60px 20px;color:var(--muted)}
</style>
</head>
<body>
<div class="container">
  <header class="topbar">
    <div class="brand">
      <div class="logo">S</div>
      <div>
        <h1>Shooflive RED</h1>
        <p>أفلام ومسلسلات • نسخ بضغطة • مشغل مباشر</p>
      </div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <span class="pill red" id="statusPill">● جاهز</span>
      <span class="pill cyan">HLS + MP4</span>
    </div>
  </header>

  <div class="tabs">
    <button class="tab active" data-kind="movies" onclick="switchTab('movies',this)">🎬 الأفلام</button>
    <button class="tab" data-kind="episodes" onclick="switchTab('episodes',this)">📺 الحلقات</button>
  </div>

  <div class="controls">
    <input type="search" class="search-input" id="searchInput" placeholder="🔍 ابحث..." />
    <select class="cat-select" id="catSelect"><option value="">📁 كل التصنيفات</option></select>
    <button class="btn-primary" id="searchBtn">🔍 بحث</button>
  </div>

  <section class="player-card" id="playerCard">
    <div class="stage" id="stage"></div>
    <div class="player-bar">
      <div style="flex:1;min-width:200px;">
        <h2 class="now-title" id="nowTitle">—</h2>
        <span class="stream-info" id="streamInfo">—</span>
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <select class="cat-select" id="qualitySelect" style="display:none;padding:7px 12px;max-width:160px;font-size:.82rem;"></select>
        <button class="btn-ghost" id="copyMainBtn" style="display:none;">📋 نسخ الرابط</button>
        <button class="btn-ghost" id="serversBtn" style="display:none;">📡 السيرفرات</button>
        <button class="btn-ghost" id="closeBtn">✕ إغلاق</button>
      </div>
    </div>
    <div class="servers-box" id="serversBox"></div>
  </section>

  <div class="grid" id="grid"></div>
  <div style="text-align:center;margin-top:24px;">
    <button class="btn-ghost cyan" id="moreBtn" style="display:none;padding:12px 32px;">تحميل المزيد ⬇</button>
  </div>
</div>
<div class="toast" id="toast"></div>

<script>
const API = "https://shooflive.watch/wp-json/wp/v2";
let kind = "movies", page = 1, totalPages = 1, currentCat = "", currentSearch = "";
let plyr = null, hls = null, currentVideoUrl = "";

const $ = id => document.getElementById(id);
const catSelect=$("catSelect"),searchInput=$("searchInput"),searchBtn=$("searchBtn");
const grid=$("grid"),statusPill=$("statusPill"),moreBtn=$("moreBtn");
const playerCard=$("playerCard"),stage=$("stage"),nowTitle=$("nowTitle");
const streamInfo=$("streamInfo"),qualitySelect=$("qualitySelect");
const closeBtn=$("closeBtn"),serversBtn=$("serversBtn"),serversBox=$("serversBox");
const copyMainBtn=$("copyMainBtn");

function decodeHtml(s){const t=document.createElement("textarea");t.innerHTML=s||"";return t.value;}
function toast(m,cyan){
  const t=$("toast");t.textContent=m;
  t.className="toast show"+(cyan?" cyan":"");
  clearTimeout(t._tm);
  t._tm=setTimeout(()=>t.classList.remove("show"),2200);
}
function copyText(txt){
  navigator.clipboard.writeText(txt).then(()=>toast("✅ تم النسخ: "+(txt.length>40?txt.slice(0,40)+"...":txt),true))
  .catch(()=>fallbackCopy(txt));
}
function fallbackCopy(txt){
  const ta=document.createElement("textarea");
  ta.value=txt;ta.style.position="fixed";ta.style.opacity="0";
  document.body.appendChild(ta);ta.select();
  try{document.execCommand("copy");toast("✅ تم النسخ!",true);}catch(e){toast("❌ فشل النسخ");}
  document.body.removeChild(ta);
}

async function loadCategories(){
  catSelect.innerHTML='<option value="">📁 كل التصنيفات</option>';
  try{
    const res=await fetch(`${API}/categories?per_page=60&orderby=count&order=desc`);
    const cats=await res.json();
    cats.filter(c=>c.count>0).forEach(c=>{
      const o=document.createElement("option");
      o.value=c.id;o.textContent=`📁 ${decodeHtml(c.name)} (${c.count})`;
      catSelect.appendChild(o);
    });
  }catch(e){console.error(e);}
}

async function loadPosts(append=false){
  if(!append){page=1;grid.innerHTML="";}
  statusPill.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px;"></span> تحميل...';
  const params=new URLSearchParams({
    page:String(page),per_page:"24",_embed:"wp:featuredmedia"
  });
  if(currentCat)params.set("categories",currentCat);
  if(currentSearch)params.set("search",currentSearch);
  try{
    const res=await fetch(`${API}/${kind}?${params}`);
    const total=parseInt(res.headers.get("X-WP-TotalPages")||"1",10);
    totalPages=total;
    const posts=await res.json();
    statusPill.textContent="● متصل";
    if(!Array.isArray(posts)){throw new Error("not array");}
    posts.forEach(item=>{
      const title=decodeHtml(item.title?.rendered||"");
      const thumb=item._embedded?.["wp:featuredmedia"]?.[0]?.source_url||"";
      const slug=item.slug;
      const btn=document.createElement("button");
      btn.className="card";
      btn.innerHTML=`<div class="thumb">${thumb?`<img src="${thumb}" loading="lazy"/>`:""}</div><div class="card-body"><div class="card-title">${title}</div></div>`;
      btn.onclick=()=>playPost(kind,slug,title,thumb);
      grid.appendChild(btn);
    });
    moreBtn.style.display=page<totalPages?"inline-block":"none";
  }catch(e){
    statusPill.textContent="● خطأ";
    console.error(e);
  }
}

function switchTab(k,btn){
  kind=k;
  document.querySelectorAll(".tab").forEach(t=>t.classList.remove("active"));
  btn.classList.add("active");
  loadCategories();
  loadPosts(false);
}

function cleanup(){
  if(hls){hls.destroy();hls=null;}
  if(plyr){plyr.destroy();plyr=null;}
  stage.innerHTML="";
  qualitySelect.style.display="none";qualitySelect.innerHTML="";
  serversBox.classList.remove("show");serversBox.innerHTML="";
  serversBtn.style.display="none";copyMainBtn.style.display="none";
  currentVideoUrl="";
}

function renderServers(servers){
  if(!servers||!servers.length){serversBtn.style.display="none";return;}
  serversBtn.style.display="inline-block";
  serversBox.innerHTML='<h4>📡 كل السيرفرات — اضغط نسخ لنقل الرابط</h4>';
  servers.forEach(s=>{
    const row=document.createElement("div");
    row.className="server-row";
    row.innerHTML=`
      <span class="host-tag">${s.host}</span>
      <span class="server-url">${s.url}</span>
      <button class="copy-btn">📋 نسخ</button>
      <a class="open-btn" href="${s.url}" target="_blank">▶ فتح</a>
    `;
    row.querySelector(".copy-btn").onclick=()=>copyText(s.url);
    serversBox.appendChild(row);
  });
}

async function playPost(k,slug,title,poster){
  cleanup();
  playerCard.classList.add("show");
  playerCard.scrollIntoView({behavior:"smooth",block:"start"});
  nowTitle.textContent=title;
  streamInfo.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px;"></span> جاري استخراج رابط الفيديو...';

  try{
    const data=await (await fetch(`/api/resolve?kind=${k}&slug=${encodeURIComponent(slug)}`)).json();
    renderServers(data.servers);
    if(data.mode!=="direct"){
      streamInfo.textContent="⚠️ لا يوجد سيرفر مباشر — استخدم قائمة السيرفرات";
      if(data.servers && data.servers.length>0){
        const first=data.servers.find(s=>["ok.ru","vk.com","dailymotion","youtube","vimeo"].includes(s.host))||data.servers[0];
        const ifr=document.createElement("iframe");
        ifr.src=first.url;ifr.allowFullscreen=true;
        ifr.setAttribute("allow","autoplay; encrypted-media; picture-in-picture; fullscreen");
        stage.appendChild(ifr);
      }
      return;
    }

    const video=document.createElement("video");
    video.playsInline=true;video.controls=true;
    if(poster)video.poster=poster;
    stage.appendChild(video);

    if(data.mp4 && data.mp4.length>0){
      const best=data.mp4[data.mp4.length-1];
      video.src=best.url;currentVideoUrl=best.url;
      copyMainBtn.style.display="inline-block";
      copyMainBtn.onclick=()=>copyText(best.url);
      qualitySelect.style.display="inline-block";
      data.mp4.forEach((m,idx)=>{
        const o=document.createElement("option");
        o.value=m.url;o.textContent=`💎 ${m.quality}`;
        if(idx===data.mp4.length-1)o.selected=true;
        qualitySelect.appendChild(o);
      });
      qualitySelect.onchange=()=>{
        const cur=video.currentTime;
        video.src=qualitySelect.value;video.currentTime=cur;
        currentVideoUrl=qualitySelect.value;
        copyMainBtn.onclick=()=>copyText(qualitySelect.value);
        video.play().catch(()=>{});
      };
      plyr=new Plyr(video,{autoplay:true});
      streamInfo.innerHTML=`✅ يعمل <span class="pill cyan" style="font-size:.72rem;padding:2px 8px;">${best.quality}</span> — <strong style="color:var(--red)">${data.host}</strong>`;
    } else if(data.hls && window.Hls && Hls.isSupported()){
      hls=new Hls();hls.loadSource(data.hls);hls.attachMedia(video);
      hls.on(Hls.Events.MANIFEST_PARSED,()=>{
        plyr=new Plyr(video,{autoplay:true});
        currentVideoUrl=data.hls;
        copyMainBtn.style.display="inline-block";
        copyMainBtn.onclick=()=>copyText(data.hls);
        streamInfo.innerHTML=`✅ يعمل <span class="pill cyan" style="font-size:.72rem;padding:2px 8px;">HLS</span> — <strong style="color:var(--red)">${data.host}</strong>`;
      });
    }
  }catch(e){
    streamInfo.textContent="❌ خطأ في الاتصال";
    console.error(e);
  }
}

serversBtn.onclick=()=>serversBox.classList.toggle("show");
closeBtn.onclick=()=>{cleanup();playerCard.classList.remove("show");};
catSelect.onchange=()=>{currentCat=catSelect.value;loadPosts(false);};
searchBtn.onclick=()=>{currentSearch=searchInput.value.trim();loadPosts(false);};
searchInput.addEventListener("keydown",e=>{if(e.key==="Enter"){currentSearch=searchInput.value.trim();loadPosts(false);}});
moreBtn.onclick=()=>{page++;loadPosts(true);};

loadCategories();
loadPosts(false);
</script>
</body>
</html>
"""

# ============================================================
#  HTTP Handler
# ============================================================
class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, body, ctype="text/html; charset=utf-8", status=200):
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            self._send(HTML_PAGE)
        elif parsed.path == "/api/resolve":
            qs = urllib.parse.parse_qs(parsed.query)
            kind = qs.get("kind", ["movies"])[0]
            slug = qs.get("slug", [""])[0]
            try:
                res = resolve_content(kind, slug)
            except Exception as e:
                res = {"mode": "error", "error": str(e), "servers": [], "mp4": [], "hls": ""}
            self._send(json.dumps(res, ensure_ascii=False), "application/json; charset=utf-8")
        else:
            self._send("404", "text/plain", 404)

    def log_message(self, fmt, *args):
        if args and "/api/" in str(args[0]):
            print(f"[api] {args[0]}")

# ============================================================
if __name__ == "__main__":
    port = 8080
    socketserver.TCPServer.allow_reuse_address = True
    print("=" * 60)
    print(" 🔴 Shooflive RED — أحمر × سماوي")
    print(f" 🌐 افتح: http://127.0.0.1:{port}")
    print("=" * 60)
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        httpd.serve_forever()