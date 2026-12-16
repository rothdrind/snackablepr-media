#!/usr/bin/env python3
"""Builds snackablepr.com (static) from site/content. Standard library only.

usage: python3 site/build.py [--out DIR] [--content DIR ...] [--base-url URL]
  --content can repeat (the GitHub Action passes one folder per branch); articles with the
  same slug: the newest "updated"/"date" wins.
Article = content/articles/<slug>.json, image files in content/img/. Schema: see site/README.md.
"""
import argparse, datetime as dt, html, json, os, re, shutil, sys
from email.utils import format_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = json.load(open(os.path.join(HERE, "config.json")))
ICONS = json.load(open(os.path.join(HERE, "assets", "icons.json")))
E = lambda s: html.escape(str(s or ""), quote=True)


def icon(name):
    return f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{ICONS[name]}"/></svg>'


# ---------- markdown-lite ----------
def inline(s):
    s = E(s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)",
               lambda m: f'<a href="{m.group(2)}"' + (' rel="noopener" target="_blank"' if m.group(2).startswith("http") else "") + f">{m.group(1)}</a>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    return s


def markdown(md):
    out, para, lst, stats = [], [], None, []
    def flush():
        nonlocal para, lst, stats
        if para: out.append("<p>" + inline(" ".join(para)) + "</p>"); para = []
        if lst: out.append(f"<{lst[0]}>" + "".join(f"<li>{inline(i)}</li>" for i in lst[1]) + f"</{lst[0]}>"); lst = None
        if stats: out.append('<div class="stat">' + "".join(f"<div><b>{E(a)}</b><span>{inline(b)}</span></div>" for a, b in stats) + "</div>"); stats = []
    for raw in md.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line: flush(); continue
        if line.startswith("## "): flush(); out.append(f"<h2>{inline(line[3:])}</h2>"); continue
        if line.startswith("> "): flush(); out.append(f"<blockquote>{inline(line[2:])}</blockquote>"); continue
        if line.startswith("!stat "):
            if para or lst: flush()
            a, _, b = line[6:].partition("|"); stats.append((a.strip(), b.strip())); continue
        m = re.match(r"^(-|\d+\.)\s+(.*)", line)
        if m:
            kind = "ul" if m.group(1) == "-" else "ol"
            if para or stats or (lst and lst[0] != kind): flush()
            lst = lst or (kind, []); lst[1].append(m.group(2)); continue
        if lst or stats: flush()
        para.append(line)
    flush()
    return "\n".join(out)


def title_html(t):  # *word* in a title = butter accent
    return re.sub(r"\*(.+?)\*", r"<em>\1</em>", E(t))


def plain(t):
    return re.sub(r"[*_]", "", t or "")


# ---------- data ----------
def parse_date(s):
    d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


ET = dt.timezone(dt.timedelta(hours=-5))  # display in US Eastern (standard time is fine for a date stamp)


def nice_date(d):
    d = d.astimezone(ET); return d.strftime("%b %-d, %Y")


def load(content_dirs):
    arts, imgs = {}, {}
    for cdir in content_dirs:
        adir = os.path.join(cdir, "articles")
        for f in sorted(os.listdir(adir)) if os.path.isdir(adir) else []:
            if not f.endswith(".json"): continue
            try: a = json.load(open(os.path.join(adir, f)))
            except Exception as e: print("skip", f, e, file=sys.stderr); continue
            if a.get("draft"): continue
            a["slug"] = a.get("slug") or f[:-5]
            need = [k for k in ("title", "dek", "date", "category", "body") if not a.get(k)]
            if need: print("skip", f, "missing", need, file=sys.stderr); continue
            a["_d"] = parse_date(a["date"]); a["_u"] = parse_date(a.get("updated") or a["date"])
            old = arts.get(a["slug"])
            if not old or a["_u"] >= old["_u"]: arts[a["slug"]] = a
        idir = os.path.join(cdir, "img")
        for f in os.listdir(idir) if os.path.isdir(idir) else []:
            imgs[f] = os.path.join(idir, f)
    return sorted(arts.values(), key=lambda a: a["_d"], reverse=True), imgs


def img_url(a, kind="hero"):
    im = a.get("image") or ""
    if im.startswith("http"): return im
    if not im: return "/assets/icon-512.png"
    if kind == "thumb":
        base, ext = os.path.splitext(im); return f"/img/{base}-thumb{ext}"
    return f"/img/{im}"


def yt_id(a):
    t = (a.get("trailer") or "").strip()
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([\w-]{11})", t)
    return m.group(1) if m else (t if re.fullmatch(r"[\w-]{11}", t) else "")


def read_time(a):
    return max(1, -(-len(re.findall(r"\w+", a["body"])) // 230))


# ---------- layout ----------
def socials(cls="soc", labels=True):
    s = SITE["socials"]; names = {"instagram": "Instagram", "tiktok": "TikTok", "x": "X", "youtube": "YouTube"}
    return "".join(f'<a class="{cls}" href="{E(s[k])}" rel="me noopener" target="_blank" aria-label="{names[k]}">{icon(k)}{names[k] if labels else ""}</a>' for k in names if s.get(k))


def page(title, body, *, desc=None, path="/", image=None, kind="website", extra_head="", nav=None, ld=None):
    url = SITE["base_url"].rstrip("/") + path
    desc = desc or SITE["tagline"]; image = image or "/assets/icon-512.png"
    image_abs = image if image.startswith("http") else SITE["base_url"].rstrip("/") + image
    full = title if title == SITE["name"] else f"{title} | {SITE['name']}"
    navl = [("/", "Latest"), ("/#film", "Film"), ("/#tv", "TV"), ("/#gaming", "Gaming"), ("/#trailers", "Trailers"), ("/about/", "About"), ("/contact/", "Contact")]
    navh = "".join(f'<a href="{h}"' + (' aria-current="page"' if nav == h else "") + f">{t}</a>" for h, t in navl)
    ldj = f'<script type="application/ld+json">{json.dumps(ld)}</script>' if ld else ""
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(full)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{E(url)}">
<meta name="theme-color" content="#0E0E0E">
<meta property="og:site_name" content="{E(SITE['name'])}"><meta property="og:type" content="{kind}">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(url)}"><meta property="og:image" content="{E(image_abs)}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:site" content="@snackablepr">
<link rel="icon" href="/assets/icon-32.png" sizes="32x32"><link rel="apple-touch-icon" href="/assets/icon-180.png">
<link rel="alternate" type="application/rss+xml" title="{E(SITE['name'])}" href="/feed.xml">
<link rel="preload" href="/assets/fonts/anton.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/style.css?v={SITE['_v']}">{extra_head}{ldj}
</head><body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap"><a class="brand" href="/" aria-label="{E(SITE['name'])} home">Snackable PR</a>
<nav class="nav" id="nav" aria-label="Main">{navh}</nav><a class="cta" href="/links/">Follow</a>
<button class="menu" type="button" aria-label="Menu" aria-expanded="false" aria-controls="nav"><span></span><span></span></button></div></header>
<script>{{const m=document.querySelector('.menu'),n=document.getElementById('nav');m.addEventListener('click',()=>{{const o=m.getAttribute('aria-expanded')!='true';m.setAttribute('aria-expanded',o);n.classList.toggle('open',o)}});n.addEventListener('click',e=>{{if(e.target.tagName=='A'){{m.setAttribute('aria-expanded','false');n.classList.remove('open')}}}})}}</script>
<main id="main">{body}</main>
<footer class="foot"><div class="wrap"><span>© {dt.date.today().year} {E(SITE['name'])}. Entertainment news, bite-sized.</span>
<nav><a href="/contact/">Contact</a><a href="/contact/#tip">Send a tip</a><a href="/links/">Links</a><a href="/about/">About</a><a href="/feed.xml">RSS</a></nav></div></footer>
</body></html>"""


def card(a, lead=False):
    c = a["category"]
    return f"""<a class="card{' is-lead' if lead else ''}" href="/news/{a['slug']}/" data-cat="{E(c.lower().replace(' ', '-'))}">
<div class="media">{'<span class="play" aria-hidden="true">▶ Trailer</span>' if yt_id(a) else ''}<img src="{E(img_url(a, 'thumb'))}" alt="{E(a.get('image_alt') or plain(a['title']))}" loading="lazy" width="640" height="400"></div>
<span class="kicker">{E(c)}</span><h3 class="display">{title_html(a['title'])}</h3><p>{E(a['dek'])}</p>
<div class="meta"><span>{nice_date(a['_d'])}</span><span>{read_time(a)} min read</span></div></a>"""


def follow_band():
    return f"""<section class="band"><div class="wrap"><div><h2 class="display">Get the snack before the meal.</h2>
<p>Breaking film, TV and gaming news in seconds, every day.</p></div><div class="socials">{socials()}</div></div></section>"""


def ticker(arts):
    if not arts: return ""
    items = "".join(f'<a href="/news/{a["slug"]}/"><b>{E(a["category"])}</b>{E(plain(a["title"]))}</a>' for a in arts[:8])
    return f'<div class="ticker" aria-label="Latest headlines"><div class="track">{items}{items.replace("<a ", "<a tabindex=\"-1\" aria-hidden=\"true\" ")}</div></div>'


def home(arts):
    if not arts:
        body = '<section class="page"><h1 class="display">Fresh news <em>soon.</em></h1></section>' + follow_band()
        return page(SITE["name"], body, nav="/")
    lead, rest = arts[0], arts[1:]
    cats = ["Film", "TV", "Gaming", "Trailers"] + sorted({a["category"] for a in arts} - {"Film", "TV", "Gaming", "Trailers"})
    slug = lambda c: c.lower().replace(" ", "-")
    chips = '<button class="chip" aria-pressed="true" data-f="all">All</button>' + "".join(f'<button class="chip" aria-pressed="false" data-f="{E(slug(c))}">{E(c)}</button>' for c in cats)
    body = f"""{ticker(arts)}
<div class="wrap"><a class="lead" id="lead" href="/news/{lead['slug']}/">
<div class="media"><img src="{E(img_url(lead))}" alt="{E(lead.get('image_alt') or plain(lead['title']))}" width="1600" height="900" fetchpriority="high"></div>
<div><span class="kicker">{E(lead['category'])} · Latest</span><h1 class="display">{title_html(lead['title'])}</h1><p>{E(lead['dek'])}</p>
<div class="meta" style="margin-bottom:20px"><span>{nice_date(lead['_d'])}</span><span>{read_time(lead)} min read</span></div>
<span class="btn">Read the story →</span></div></a>
<div class="sec" id="feed-top"><h2 class="display" id="feed-title">The <i>feed</i></h2><div class="filters" role="group" aria-label="Filter by category">{chips}</div></div>
<div class="grid" id="feed">{card(lead, True)}{''.join(card(a) for a in rest)}</div>
<p class="meta empty" id="empty" hidden>No stories here yet. New ones land every day.</p></div>
{follow_band()}
<script>
{{const b=document.querySelectorAll('.chip'),c=document.querySelectorAll('#feed .card'),lead=document.getElementById('lead'),em=document.getElementById('empty'),nav=document.querySelectorAll('.nav a');
const f=v=>{{if(![...b].some(x=>x.dataset.f==v))v='all';let n=0;
b.forEach(x=>x.setAttribute('aria-pressed',x.dataset.f==v));
c.forEach(x=>{{const show=v=='all'?!x.classList.contains('is-lead'):x.dataset.cat==v;x.hidden=!show;if(show)n++}});
lead.hidden=v!='all';em.hidden=n>0||v=='all';
nav.forEach(a=>{{const h=a.getAttribute('href');const on=v=='all'?h=='/':h.endsWith('#'+v);on?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current')}});
if(v!='all')document.getElementById('feed-top').scrollIntoView({{block:'start'}})}};
b.forEach(x=>x.addEventListener('click',()=>{{const v=x.dataset.f;if(v=='all'){{history.replaceState(null,'',location.pathname);f('all')}}else location.hash=v}}));
addEventListener('hashchange',()=>f(location.hash.slice(1)||'all'));f(location.hash.slice(1)||'all')}}
</script>"""
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": SITE["name"], "url": SITE["base_url"]}
    return page(SITE["name"], body, nav="/", desc=SITE["tagline"], image=img_url(lead), ld=ld)


def article(a, arts):
    url = f"/news/{a['slug']}/"
    social = a.get("social") or {}
    names = {"instagram": ("Instagram", "Watch on Instagram"), "tiktok": ("TikTok", "Watch on TikTok"), "youtube": ("YouTube", "Watch the Short"), "x": ("X", "See it on X")}
    watch = "".join(f'<a class="btn ghost" href="{E(social[k])}" target="_blank" rel="noopener">{icon(k)}{v[1]}</a>' for k, v in names.items() if (social.get(k) or "").startswith("http"))
    watch = f'<section class="watch"><span class="kicker">The 30-second version</span><div class="row">{watch}</div></section>' if watch else ""
    srcs = "".join(f'<li><a href="{E(s["url"])}" target="_blank" rel="noopener">{E(s["name"])} ↗</a></li>' for s in a.get("sources", []) if s.get("url"))
    srcs = f'<section class="sources"><h3>Sources</h3><ul>{srcs}</ul></section>' if srcs else ""
    take = f'<section class="take"><div><h2 class="display">Our take</h2><p>{inline(a["take"])}</p></div></section>' if a.get("take") else ""
    cred = f'<figcaption>{E(a["image_credit"])}</figcaption>' if a.get("image_credit") else ""
    vid = yt_id(a); alt = E(a.get("image_alt") or plain(a["title"]))
    hero = (f'<figure class="hero"><div class="video" data-id="{vid}"><button type="button" aria-label="Play trailer" style="background-image:url({E(img_url(a))})"><span>▶</span></button></div>'
            f'<figcaption>Official trailer{" · " + E(a["image_credit"].replace("Image: ", "")) if a.get("image_credit") else ""}</figcaption></figure>'
            '<script>document.querySelectorAll(".video button").forEach(b=>b.addEventListener("click",()=>{const d=b.parentNode;d.innerHTML=\'<iframe src="https://www.youtube-nocookie.com/embed/\'+d.dataset.id+\'?autoplay=1&rel=0" title="Trailer" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>\'}))</script>') if vid else \
           f'<figure class="hero"><img src="{E(img_url(a))}" alt="{alt}" width="1600" height="900" fetchpriority="high">{cred}</figure>'

    more = [x for x in arts if x["slug"] != a["slug"]]
    same = [x for x in more if x["category"] == a["category"]][:3]
    more = (same + [x for x in more if x not in same])[:3]
    more_h = f'<div class="wrap more"><div class="sec"><h2 class="display">Keep <i>snacking</i></h2></div><div class="grid">{"".join(card(x) for x in more)}</div></div>' if more else ""
    share = f"""<div class="share"><a class="icon-btn" href="https://x.com/intent/post?url={E(SITE['base_url'] + url)}&text={E(plain(a['title']))}" target="_blank" rel="noopener" aria-label="Share on X">{icon('x')}</a>
<button class="icon-btn" type="button" aria-label="Copy link" onclick="navigator.share?navigator.share({{url:location.href,title:document.title}}):navigator.clipboard.writeText(location.href).then(()=>{{this.style.background='#FFD23F'}})"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.6 13.4a1 1 0 0 1 0-1.4l3.5-3.5a1 1 0 1 1 1.4 1.4L12 13.4a1 1 0 0 1-1.4 0Zm-2.8 6.4a4.5 4.5 0 0 1-3.2-7.7l2.5-2.5a1 1 0 1 1 1.4 1.4L6 13.5a2.5 2.5 0 0 0 3.5 3.5l2.5-2.5a1 1 0 1 1 1.4 1.4L11 18.5a4.5 4.5 0 0 1-3.2 1.3Zm8.3-5.8a1 1 0 0 1-.7-1.7L18 9.8A2.5 2.5 0 0 0 14.5 6.3L12 8.8a1 1 0 1 1-1.4-1.4L13.1 5a4.5 4.5 0 1 1 6.3 6.3L17 13.7a1 1 0 0 1-.9.3Z"/></svg></button></div>"""
    body = f"""<article>
<header class="article"><a class="kicker" href="/#{E(a['category'].lower().replace(' ', '-'))}">{E(a['category'])}</a>
<h1 class="display">{title_html(a['title'])}</h1><p class="dek">{E(a['dek'])}</p>
<div class="byline"><img src="/assets/icon-180.png" alt="" width="38" height="38"><div><strong>Snackable PR Newsroom</strong>
<div class="meta"><span><time datetime="{a['_d'].isoformat()}">{nice_date(a['_d'])}</time></span><span>{read_time(a)} min read</span></div></div>{share}</div></header>
{hero}
<div class="prose">{markdown(a['body'])}</div>
{take}{watch}{srcs}
<section class="tipbox"><div><b class="display">Know something we don't?</b><span>Send us a story tip or press release. We read every one.</span></div><a class="btn" href="/contact/#tip">Send a tip →</a></section>
</article>{more_h}{follow_band()}"""
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": plain(a["title"])[:110], "description": a["dek"],
          "datePublished": a["_d"].isoformat(), "dateModified": a["_u"].isoformat(), "image": [SITE["base_url"].rstrip("/") + img_url(a)],
          "author": {"@type": "Organization", "name": SITE["name"], "url": SITE["base_url"]},
          "publisher": {"@type": "Organization", "name": SITE["name"], "logo": {"@type": "ImageObject", "url": SITE["base_url"].rstrip("/") + "/assets/icon-512.png"}},
          "mainEntityOfPage": SITE["base_url"].rstrip("/") + url}
    if vid: ld["video"] = {"@type": "VideoObject", "name": plain(a["title"]), "description": a["dek"], "thumbnailUrl": SITE["base_url"].rstrip("/") + img_url(a), "uploadDate": a["_d"].isoformat(), "embedUrl": f"https://www.youtube-nocookie.com/embed/{vid}"}
    head = f'<meta property="article:published_time" content="{a["_d"].isoformat()}">'
    return page(plain(a["title"]), body, desc=a["dek"], path=url, image=img_url(a), kind="article", extra_head=head, ld=ld)


def links(arts):
    extra = "".join(f'<a class="link" href="{E(l["url"])}"><img src="{E(l.get("image") or "/assets/icon-180.png")}" alt="" loading="lazy"><span><b>{E(l["title"])}</b><small>{E(l.get("note", ""))}</small></span></a>' for l in SITE.get("pinned_links", []))
    latest = "".join(f'<a class="link" href="/news/{a["slug"]}/"><img src="{E(img_url(a, "thumb"))}" alt="" loading="lazy" width="64" height="64"><span><small>{E(a["category"])} · {nice_date(a["_d"])}</small><b>{E(plain(a["title"]))}</b></span></a>' for a in arts[:SITE.get("links_count", 12)])
    body = f"""<section class="lib"><img class="logo" src="/assets/icon-192.png" alt="Snackable PR logo" width="96" height="96">
<h1 class="display">Snackable PR</h1><p class="tag">{E(SITE['tagline'])}</p><div class="socials">{socials(labels=False)}</div>
{('<h2>Pinned</h2>' + extra) if extra else ''}
<h2>Latest stories</h2>{latest or '<p class="meta">Stories coming soon.</p>'}
<a class="link big" href="/">See every story →</a></section>"""
    return page("Links", body, path="/links/", desc="Every Snackable PR story, plus where to follow us.", nav="/links/")


def about():
    body = f"""<section class="page"><span class="kicker">About</span><h1 class="display">Entertainment news, <em>bite-sized.</em></h1>
<p>Snackable PR serves up the biggest film, TV and gaming stories as fast, punchy posts and reels, then goes deeper here: the numbers, the context and what it means.</p>
<p>Every story credits and links the outlets that reported it first. Spotted a mistake? Message us on any of our socials and we'll fix it.</p>
<div class="socials" style="margin-top:28px">{socials()}</div></section>"""
    return page("About", body, path="/about/", nav="/about/")


def contact():
    key = SITE.get("web3forms_key", "")
    reasons = [("press", "Press inquiry", "Media requests, interviews, press releases"),
               ("tip", "Story tip or lead", "Something we should be covering"),
               ("partner", "Partnerships", "Brands, studios, advertising, PR clients"),
               ("other", "Something else", "Corrections, feedback, hello")]
    opts = "".join(f'<label class="opt"><input type="radio" name="reason" value="{v}" id="r-{v}"{" checked" if i == 0 else ""}><span><b>{t}</b><small>{d}</small></span></label>' for i, (v, t, d) in enumerate(reasons))
    note = "" if key else '<p class="formnote" id="offline">The form goes live shortly. Until then, DM us on Instagram or X.</p>'
    body = f"""<section class="page contact"><span class="kicker">Contact</span><h1 class="display">Talk to <em>us.</em></h1>
<p>Press inquiries, story tips, partnerships. Pick a topic and we'll get back to you.</p>{note}
<form id="cf" novalidate data-key="{E(key)}">
<fieldset class="opts"><legend>What's this about?</legend>{opts}</fieldset>
<div class="row2"><label>Your name<input id="f-name" name="name" autocomplete="name" required></label>
<label>Email<input id="f-email" name="email" type="email" autocomplete="email" required></label></div>
<label id="org-wrap">Outlet or company <span class="opt-l">(optional)</span><input id="f-org" name="organization" autocomplete="organization"></label>
<label>Link <span class="opt-l">(optional: article, press kit, trailer, socials)</span><input id="f-link" name="link" type="url" inputmode="url" placeholder="https://"></label>
<label><span id="msg-l">Message</span><textarea id="f-msg" name="message" rows="6" required></textarea></label>
<label class="check"><input type="checkbox" id="f-anon" name="keep_anonymous" value="yes"> Keep me anonymous if you use this tip</label>
<input type="checkbox" name="botcheck" class="hp" tabindex="-1" autocomplete="off" aria-hidden="true">
<button class="btn" type="submit" id="send">Send message →</button><p class="formmsg" id="fmsg" role="status" aria-live="polite"></p>
</form></section>
<script>
{{const f=document.getElementById('cf'),m=document.getElementById('fmsg'),b=document.getElementById('send'),ml=document.getElementById('msg-l'),org=document.getElementById('org-wrap'),anon=document.querySelector('.check');
const L={{press:'What do you need?',tip:'What’s the story?',partner:'Tell us about it',other:'Message'}};
const sync=()=>{{const r=f.reason.value;ml.textContent=L[r];org.hidden=r=='tip';anon.hidden=r!='tip'}};
f.querySelectorAll('[name=reason]').forEach(x=>x.addEventListener('change',sync));
const h=location.hash.slice(1);if(L[h]){{document.getElementById('r-'+h).checked=true}}sync();
f.addEventListener('submit',async e=>{{e.preventDefault();m.className='formmsg';
for(const id of ['f-name','f-email','f-msg']){{const el=document.getElementById(id);if(!el.value.trim()||!el.checkValidity()){{m.textContent='Please add your '+(id=='f-msg'?'message':id=='f-email'?'email address':'name')+'.';el.focus();return}}}}
if(!f.dataset.key){{m.textContent='The form isn’t live yet. Please DM us on Instagram or X.';return}}
const d=Object.fromEntries(new FormData(f));if(d.botcheck)return;
const lab={{press:'Press inquiry',tip:'Story tip',partner:'Partnership',other:'Message'}}[d.reason];
const payload={{access_key:f.dataset.key,subject:'[Snackable PR] '+lab+' from '+d.name,from_name:'snackablepr.com',topic:lab,name:d.name,email:d.email,organization:d.organization||'',link:d.link||'',message:d.message,keep_anonymous:d.keep_anonymous?'yes':'no',page:location.href}};
b.disabled=true;b.textContent='Sending…';
try{{const r=await fetch('https://api.web3forms.com/submit',{{method:'POST',headers:{{'Content-Type':'application/json',Accept:'application/json'}},body:JSON.stringify(payload)}});const j=await r.json();
if(!j.success)throw new Error(j.message);f.reset();sync();m.className='formmsg ok';m.textContent='Got it, thanks! We’ll be in touch if it’s a fit.'}}
catch(err){{m.className='formmsg err';m.textContent='That didn’t send. Please try again, or DM us on Instagram or X.'}}
b.disabled=false;b.textContent='Send message →'}})}}
</script>"""
    return page("Contact", body, path="/contact/", desc="Press inquiries, story tips and partnerships for Snackable PR.", nav="/contact/")


def notfound():
    return page("Not found", '<section class="page"><span class="kicker">404</span><h1 class="display">This one got <em>eaten.</em></h1><p>The page you wanted is gone or never existed.</p><p><a class="btn" href="/">Back to the latest →</a></p></section>', path="/404")


def feed(arts):
    b = SITE["base_url"].rstrip("/")
    items = "".join(f"""<item><title>{E(plain(a['title']))}</title><link>{b}/news/{a['slug']}/</link><guid>{b}/news/{a['slug']}/</guid>
<pubDate>{format_datetime(a['_d'])}</pubDate><category>{E(a['category'])}</category><description>{E(a['dek'])}</description></item>""" for a in arts[:30])
    return f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{E(SITE['name'])}</title><link>{b}/</link>
<description>{E(SITE['tagline'])}</description><language>en-us</language>{items}</channel></rss>"""


def sitemap(arts):
    b = SITE["base_url"].rstrip("/")
    urls = [("/", None), ("/links/", None), ("/about/", None), ("/contact/", None)] + [(f"/news/{a['slug']}/", a["_u"]) for a in arts]
    return '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
        f"<url><loc>{b}{u}</loc>" + (f"<lastmod>{d.date().isoformat()}</lastmod>" if d else "") + "</url>" for u, d in urls) + "</urlset>"


def write(out, rel, text):
    p = os.path.join(out, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "_out"))
    ap.add_argument("--content", action="append")
    ap.add_argument("--base-url")
    o = ap.parse_args()
    if o.base_url: SITE["base_url"] = o.base_url
    import hashlib
    SITE["_v"] = hashlib.sha1(open(os.path.join(HERE, "assets", "style.css"), "rb").read()).hexdigest()[:8]
    arts, imgs = load(o.content or [os.path.join(HERE, "content")])
    if os.path.isdir(o.out): shutil.rmtree(o.out)
    shutil.copytree(os.path.join(HERE, "assets"), os.path.join(o.out, "assets"), ignore=shutil.ignore_patterns("icons.json"))
    os.makedirs(os.path.join(o.out, "img"))
    for f, p in imgs.items(): shutil.copy2(p, os.path.join(o.out, "img", f))
    write(o.out, "index.html", home(arts))
    for a in arts: write(o.out, f"news/{a['slug']}/index.html", article(a, arts))
    write(o.out, "links/index.html", links(arts))
    write(o.out, "about/index.html", about())
    write(o.out, "contact/index.html", contact())
    write(o.out, "404.html", notfound())
    write(o.out, "feed.xml", feed(arts))
    write(o.out, "sitemap.xml", sitemap(arts))
    write(o.out, "robots.txt", f"User-agent: *\nAllow: /\nSitemap: {SITE['base_url'].rstrip('/')}/sitemap.xml\n")
    write(o.out, "_headers", "/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n/img/*\n  Cache-Control: public, max-age=604800\n/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n")
    write(o.out, "_redirects", "/link /links/ 301\n/bio /links/ 301\n")
    print(f"built {len(arts)} articles, {len(imgs)} images -> {o.out}")


if __name__ == "__main__":
    main()
