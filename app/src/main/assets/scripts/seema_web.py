# ============================================================
#  CimaWbas RED - نسخة كاملة (مبنية على cimalight_red.py)
#  ألوان: أحمر + سماوي | نسخ بضغطة | مشغل مباشر
#  التشغيل: python cimawbas_red.py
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
from playwright.sync_api import sync_playwright

BASE = "https://cimawbas.sbs"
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
    if len(_CACHE) > 300:
        _CACHE.popitem(last=False)

# ---------------- Playwright ----------------
_pw = None
_browser = None

def get_browser():
    global _pw, _browser
    if _browser is None:
        _pw = sync_playwright().start()
        _browser = _pw.chromium.launch(headless=True, args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox", "--disable-dev-shm-usage"
        ])
    return _browser

def new_page():
    ctx = get_browser().new_context(
        user_agent=UA,
        viewport={"width": 1366, "height": 900},
        extra_http_headers={"Referer": BASE + "/"},
    )
    ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
    return ctx, ctx.new_page()

# ============================================================
#  جلب صفحة تصنيف (urllib — سريع)
# ============================================================
def fetch_text(url, referer=f"{BASE}/", timeout=20):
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

# ============================================================
#  استخراج روابط الأفلام من صفحة تصنيف
# ============================================================
def extract_movies(html_text):
    if not html_text: return []
    movies = []
    seen = set()
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']*watch\.php\?vid=([a-f0-9]+)[^"\']*)["\'][^>]*>(.*?)</a>', html_text, re.I | re.DOTALL):
        url, vid, inner = m.group(1), m.group(2), m.group(3)
        if vid in seen: continue
        seen.add(vid)
        title_match = re.search(r'title=["\']([^"\']+)["\']', inner)
        if title_match:
            title = title_match.group(1)
        else:
            alt_match = re.search(r'alt=["\']([^"\']+)["\']', inner)
            if alt_match:
                title = alt_match.group(1)
            else:
                text = re.sub(r'<[^>]+>', '', inner).strip()
                title = text if text else f"فيلم {vid}"
        img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', inner)
        img = img_match.group(1) if img_match else ""
        movies.append({
            "vid": vid,
            "url": url if url.startswith("http") else BASE + "/" + url.lstrip("/"),
            "title": title[:150],
            "image": img,
        })
    if not movies:
        for vid in re.findall(r'watch\.php\?vid=([a-f0-9]+)', html_text):
            if vid not in seen:
                seen.add(vid)
                movies.append({
                    "vid": vid,
                    "url": f"{BASE}/watch.php?vid={vid}",
                    "title": f"فيلم {vid}",
                    "image": "",
                })
    return movies

# ============================================================
#  جلب صفحة تصنيف مع الترقيم
# ============================================================
def fetch_category(cat="online-movies3", page=1):
    url = f"{BASE}/category.php?cat={cat}&page={page}"
    html_text = fetch_text(url)
    movies = extract_movies(html_text)
    pages = re.findall(r'page=(\d+)', html_text)
    max_page = max([int(p) for p in pages], default=1)
    return movies, max_page

# ============================================================
#  استخراج الفيديو من صفحة watch.php (Playwright)
# ============================================================
def resolve_video(vid):
    c = cache_get("v:" + vid)
    if c: return c

    url = f"{BASE}/watch.php?vid={vid}"
    ctx, page = new_page()
    videos, iframes = [], []
    try:
        def on_req(req):
            u = req.url
            if any(x in u.lower() for x in [".m3u8", ".mp4", ".mpd", "/playlist"]):
                videos.append(u)
        page.on("request", on_req)

        page.goto(url, wait_until="domcontentloaded", timeout=40000)
        page.wait_for_timeout(2000)

        for sel in ["video", ".play", "button[class*=play]", "[class*=play]",
                    ".vjs-big-play-button", "#player", ".pm-video-player",
                    "[data-control=play-pause]"]:
            try:
                page.click(sel, timeout=800)
                page.wait_for_timeout(300)
            except: pass

        for _ in range(15):
            page.wait_for_timeout(500)
            if videos: break

        for f in page.frames:
            try:
                if f.url and f.url not in ("about:blank", url):
                    iframes.append(f.url)
            except: pass

        html_content = page.content()
        for m in re.findall(r'https?://[^\s"\'<>]+\.m3u8[^\s"\'<>]*', html_content):
            videos.append(m)
        for m in re.findall(r'https?://[^\s"\'<>]+\.mp4[^\s"\'<>]*', html_content):
            videos.append(m)

        pm_match = re.search(r'pm_video_data\s*=\s*\{([^}]+)\}', html_content)
        if pm_match:
            for m in re.findall(r'https?://[^\s"\'<>]+', pm_match.group(1)):
                if any(x in m.lower() for x in ['.mp4', '.m3u8', 'video', 'stream']):
                    videos.append(m)

    except Exception as e:
        print(f"[video] خطأ: {str(e)[:100]}")
    finally:
        ctx.close()

    videos = list(dict.fromkeys(videos))
    iframes = list(dict.fromkeys(iframes))

    data = {"videos": videos, "iframes": iframes, "page_url": url}
    cache_set("v:" + vid, data)
    print(f"[video] {vid}: {len(videos)} فيديو, {len(iframes)} إطار")
    return data

# ============================================================
#  الواجهة (نفس cimalight_red)
# ============================================================
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>CimaWbas RED — مشغل مباشر</title>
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
.topbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;padding:16px 22px;background:linear-gradient(135deg, rgba(239,68,68,.08), rgba(6,182,212,.08));border:1px solid var(--border);border-radius:18px;margin-bottom:18px;box-shadow:0 4px 30px rgba(239,68,68,.08)}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,var(--red),var(--cyan));display:grid;place-items:center;font-weight:900;font-size:1.4rem;color:#fff;box-shadow:0 4px 20px rgba(239,68,68,.4)}
.brand h1{font-size:1.3rem;background:linear-gradient(90deg,var(--red),var(--cyan3));-webkit-background-clip:text;-webkit-text-fill-color:transparent;font-weight:900}
.brand p{font-size:.78rem;color:var(--muted);margin-top:2px}
.pill{padding:5px 14px;border-radius:999px;font-size:.76rem;font-weight:700;background:var(--surface2);border:1px solid var(--border);color:var(--muted)}
.pill.red{background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.4);color:var(--red)}
.pill.cyan{background:rgba(6,182,212,.15);border-color:rgba(6,182,212,.4);color:var(--cyan3)}
.tabs{display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap}
.tab{padding:10px 20px;border-radius:10px;border:1px solid var(--border);background:var(--surface2);color:var(--muted);cursor:pointer;font-weight:800;font-size:.9rem;transition:.2s}
.tab.active{background:linear-gradient(135deg,var(--red),var(--red2));color:#fff;border-color:var(--red)}
.tab:hover{transform:translateY(-1px)}
.controls{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:20px}
.search-input{flex:1;min-width:220px;padding:12px 16px;border-radius:12px;border:1px solid var(--border);background:var(--surface);color:var(--text);outline:none;font-size:.92rem;transition:.2s}
.search-input:focus{border-color:var(--cyan);box-shadow:0 0 0 3px rgba(6,182,212,.15)}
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
.spinner{width:22px;height:22px;border:3px solid var(--surface3);border-top-color:var(--red);border-radius:50%;animation:spin .8s linear infinite;display:inline-block;vertical-align:middle}
@keyframes spin{to{transform:rotate(360deg)}}
.empty{text-align:center;padding:60px 20px;color:var(--muted)}
.pagination{display:flex;justify-content:center;gap:8px;margin:20px 0;flex-wrap:wrap}
.pagination button{padding:8px 16px;border-radius:8px;border:1px solid var(--border);background:var(--surface2);color:var(--text);cursor:pointer;font-weight:700}
.pagination button.active{background:var(--red);border-color:var(--red);color:#fff}
.pagination button:hover:not(.active){background:var(--surface3)}
</style>
</head>
<body>
<div class="container">
  <header class="topbar">
    <div class="brand">
      <div class="logo">C</div>
      <div><h1>CimaWbas RED</h1><p>أفلام أونلاين • نسخ بضغطة • مشغل مباشر</p></div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <span class="pill red" id="statusPill">● جاهز</span>
      <span class="pill cyan">Playwright</span>
    </div>
  </header>

  <div class="tabs">
    <button class="tab active" data-cat="online-movies3" onclick="switchCat('online-movies3',this)">🎬 أفلام أونلاين</button>
    <button class="tab" data-cat="indian-movies1" onclick="switchCat('indian-movies1',this)">🇮🇳 هندية</button>
    <button class="tab" data-cat="turkish-movies" onclick="switchCat('turkish-movies',this)">🇹🇷 تركية</button>
  </div>

  <div class="controls">
    <input type="search" class="search-input" id="searchInput" placeholder="🔍 ابحث..." />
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
        <button class="btn-ghost" id="copyMainBtn" style="display:none;">📋 نسخ الرابط</button>
        <button class="btn-ghost" id="serversBtn" style="display:none;">📡 السيرفرات</button>
        <button class="btn-ghost" id="closeBtn">✕ إغلاق</button>
      </div>
    </div>
    <div class="servers-box" id="serversBox"></div>
  </section>

  <div class="grid" id="grid"></div>
  <div class="pagination" id="pagination"></div>
</div>
<div class="toast" id="toast"></div>

<script>
let currentCat = "online-movies3", currentPage = 1, totalPages = 1;
let plyr = null, hls = null, currentVideoUrl = "";

const $ = id => document.getElementById(id);
const grid=$("grid"),statusPill=$("statusPill"),pagination=$("pagination");
const playerCard=$("playerCard"),stage=$("stage"),nowTitle=$("nowTitle");
const streamInfo=$("streamInfo"),closeBtn=$("closeBtn"),serversBtn=$("serversBtn");
const serversBox=$("serversBox"),copyMainBtn=$("copyMainBtn");
const searchInput=$("searchInput"),searchBtn=$("searchBtn");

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

async function loadMovies(page=1){
  currentPage = page;
  grid.innerHTML="";
  statusPill.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px;"></span> تحميل...';
  try{
    const res = await fetch(`/api/category?cat=${currentCat}&page=${page}`);
    const data = await res.json();
    statusPill.textContent = "● متصل";
    if(!data.movies || data.movies.length===0){
      grid.innerHTML='<div class="empty">😕 لا توجد أفلام</div>';
      return;
    }
    data.movies.forEach(m=>{
      const btn=document.createElement("button");
      btn.className="card";
      btn.innerHTML=`<div class="thumb">${m.image?`<img src="${m.image}" loading="lazy"/>`:""}</div><div class="card-body"><div class="card-title">${m.title}</div></div>`;
      btn.onclick=()=>playVideo(m.vid, m.title, m.image);
      grid.appendChild(btn);
    });
    totalPages = data.max_page || 1;
    renderPagination();
  }catch(e){
    statusPill.textContent="● خطأ";
    console.error(e);
  }
}

function renderPagination(){
  pagination.innerHTML="";
  if(totalPages <= 1) return;
  const start = Math.max(1, currentPage - 3);
  const end = Math.min(totalPages, currentPage + 3);
  if(currentPage > 1){
    const b=document.createElement("button");b.textContent="« السابق";
    b.onclick=()=>loadMovies(currentPage-1);pagination.appendChild(b);
  }
  for(let i=start;i<=end;i++){
    const b=document.createElement("button");b.textContent=i;
    if(i===currentPage) b.className="active";
    b.onclick=()=>loadMovies(i);pagination.appendChild(b);
  }
  if(currentPage < totalPages){
    const b=document.createElement("button");b.textContent="التالي »";
    b.onclick=()=>loadMovies(currentPage+1);pagination.appendChild(b);
  }
}

function switchCat(cat,btn){
  currentCat = cat;
  document.querySelectorAll(".tab").forEach(t=>t.classList.remove("active"));
  btn.classList.add("active");
  loadMovies(1);
}

function cleanup(){
  if(hls){hls.destroy();hls=null;}
  if(plyr){plyr.destroy();plyr=null;}
  stage.innerHTML="";
  serversBox.classList.remove("show");serversBox.innerHTML="";
  serversBtn.style.display="none";copyMainBtn.style.display="none";
  currentVideoUrl="";
}

async function playVideo(vid,title,poster){
  cleanup();
  playerCard.classList.add("show");
  playerCard.scrollIntoView({behavior:"smooth",block:"start"});
  nowTitle.textContent=title;
  streamInfo.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px;"></span> جاري استخراج الفيديو... (10-20 ثانية)';

  try{
    const data=await (await fetch(`/api/resolve?vid=${vid}`)).json();
    if(data.videos && data.videos.length>0){
      const url = data.videos[0];
      const video=document.createElement("video");
      video.playsInline=true;video.controls=true;
      if(poster)video.poster=poster;
      stage.appendChild(video);
      if(url.includes(".mp4")){
        video.src=url;
        plyr=new Plyr(video,{autoplay:true});
      } else {
        hls=new Hls();hls.loadSource(url);hls.attachMedia(video);
        hls.on(Hls.Events.MANIFEST_PARSED,()=>{plyr=new Plyr(video,{autoplay:true});});
      }
      currentVideoUrl=url;
      copyMainBtn.style.display="inline-block";
      copyMainBtn.onclick=()=>copyText(url);
      streamInfo.innerHTML=`✅ يعمل — <span style="color:var(--cyan3)">${url.slice(0,60)}...</span>`;
      renderServers(data.videos.map((v,i)=>({host:"server"+(i+1), url:v})));
    } else if(data.iframes && data.iframes.length>0){
      const ifr=document.createElement("iframe");
      ifr.src=data.iframes[0];ifr.allowFullscreen=true;
      ifr.setAttribute("allow","autoplay; encrypted-media; picture-in-picture; fullscreen");
      stage.appendChild(ifr);
      streamInfo.textContent="⚠️ مشغل iframe — استخدم قائمة السيرفرات";
      renderServers(data.iframes.map((v,i)=>({host:"iframe"+(i+1), url:v})));
    } else {
      streamInfo.textContent="❌ لم يتم العثور على فيديو";
    }
  }catch(e){
    streamInfo.textContent="❌ خطأ في الاتصال";
    console.error(e);
  }
}

function renderServers(servers){
  if(!servers||!servers.length){serversBtn.style.display="none";return;}
  serversBtn.style.display="inline-block";
  serversBox.innerHTML='<h4>📡 السيرفرات المتاحة</h4>';
  servers.forEach(s=>{
    const row=document.createElement("div");
    row.className="server-row";
    row.innerHTML=`
      <span class="copy-btn" style="background:var(--surface3);color:var(--text)">${s.host}</span>
      <span class="server-url">${s.url}</span>
      <button class="copy-btn">📋 نسخ</button>
      <a class="open-btn" href="${s.url}" target="_blank">▶ فتح</a>
    `;
    row.querySelector(".copy-btn:last-of-type").onclick=()=>copyText(s.url);
    serversBox.appendChild(row);
  });
}

closeBtn.onclick=()=>{cleanup();playerCard.classList.remove("show");};
serversBtn.onclick=()=>serversBox.classList.toggle("show");
searchBtn.onclick=()=>{toast("البحث غير مدعوم — استخدم التصفح", false);};

loadMovies(1);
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
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            self._send(HTML_PAGE)
        elif parsed.path == "/api/category":
            cat = qs.get("cat", ["online-movies3"])[0]
            page = int(qs.get("page", ["1"])[0])
            try:
                movies, max_page = fetch_category(cat, page)
                self._send(json.dumps({"movies": movies, "max_page": max_page}, ensure_ascii=False),
                          "application/json; charset=utf-8")
            except Exception as e:
                self._send(json.dumps({"movies": [], "max_page": 1, "error": str(e)}),
                          "application/json; charset=utf-8")
        elif parsed.path == "/api/resolve":
            vid = qs.get("vid", [""])[0]
            try:
                res = resolve_video(vid)
            except Exception as e:
                res = {"videos": [], "iframes": [], "error": str(e)}
            self._send(json.dumps(res, ensure_ascii=False), "application/json; charset=utf-8")
        else:
            self._send("404", "text/plain", 404)

    def log_message(self, fmt, *args):
        if args and ("/api/" in str(args[0])):
            print(f"[req] {args[0]}")

# ============================================================
if __name__ == "__main__":
    port = 8080
    socketserver.TCPServer.allow_reuse_address = True
    print("=" * 60)
    print(" 🔴 CimaWbas RED — أحمر × سماوي")
    print(f" 🌐 افتح: http://127.0.0.1:{port}")
    print("=" * 60)
    print(" ⚠️ أول تحميل قد يأخذ 20-30 ثانية (Playwright)")
    print("=" * 60)
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        httpd.serve_forever()