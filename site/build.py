#!/usr/bin/env python3
"""Builds snackablepr.com (static) from site/content. Standard library only.

usage: python3 site/build.py [--out DIR] [--content DIR ...] [--base-url URL]
  --content can repeat (the GitHub Action passes one folder per branch); articles with the
  same slug: the newest "updated"/"date" wins.
Article = content/articles/<slug>.json, image files in content/img/. Schema: see site/README.md.
"""
import argparse, datetime as dt, html, json, os, re, shutil, sys, unicodedata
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


HUBS = {}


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
            if a.get("category") == "Trailers" and not a.get("trailer"): print("WARN trailer article without trailer:", f, file=sys.stderr)
            a["_d"] = parse_date(a["date"]); a["_u"] = parse_date(a.get("updated") or a["date"])
            old = arts.get(a["slug"])
            if not old or a["_u"] >= old["_u"]: arts[a["slug"]] = a
        hdir = os.path.join(cdir, "hubs")
        for f in sorted(os.listdir(hdir)) if os.path.isdir(hdir) else []:
            if not f.endswith(".json"): continue
            try: h = json.load(open(os.path.join(hdir, f)))
            except Exception as e: print("skip hub", f, e, file=sys.stderr); continue
            if not h.get("tag") or not h.get("title"): continue
            h["_u"] = parse_date(h.get("updated") or "2000-01-01T00:00:00Z")
            old = HUBS.get(h["tag"])
            if not old or h["_u"] >= old["_u"]: HUBS[h["tag"]] = h
        sdir = os.path.join(cdir, "yt-swaps")
        for f in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
            if not f.endswith(".json"): continue
            try: x = json.load(open(os.path.join(sdir, f)))
            except Exception as e: print("skip swap", f, e, file=sys.stderr); continue
            st, ours = _yid(x.get("studio", "")), _yid(x.get("ours", ""))
            if not st or not ours: continue
            if x.get("blocked"): BLOCKED.add(st); continue
            SWAPS[st] = ours
        idir = os.path.join(cdir, "img")
        for f in os.listdir(idir) if os.path.isdir(idir) else []:
            imgs[f] = os.path.join(idir, f)
    return sorted(arts.values(), key=lambda a: a["_d"], reverse=True), imgs


CORE_CATS = ["Film", "TV", "Gaming", "Trailers", "Opinion"]
slugify = lambda t: re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", plain(t)).encode("ascii", "ignore").decode().lower().replace("&", "and").replace("'", "").replace("’", ""))).strip("-")
cat_url = lambda c: f"/{slugify(c)}/"
tag_url = lambda t: f"/topics/{slugify(t)}/"
ABS = lambda u: u if u.startswith("http") else SITE["base_url"].rstrip("/") + u


def seo_title(a):
    return plain(a.get("seo_title") or a["title"])


IMG_FILES = None  # names of files in content/img (set in main); None = don't check


def img_url(a, kind="hero"):
    im = a.get("image") or ""
    if im.startswith("http"): return im
    if not im or (IMG_FILES is not None and im not in IMG_FILES): return "/assets/icon-512.png"
    if kind == "thumb":
        base, ext = os.path.splitext(im); th = f"{base}-thumb{ext}"
        if IMG_FILES is None or th in IMG_FILES: return f"/img/{th}"
    return f"/img/{im}"


PLAYER_JS = '<script>document.querySelectorAll(".video button").forEach(b=>b.addEventListener("click",()=>{const d=b.parentNode;d.innerHTML=\'<iframe src="https://www.youtube-nocookie.com/embed/\'+d.dataset.id+\'?autoplay=1&rel=0" title="Trailer" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>\'}))</script>'


SWAPS, BLOCKED = {}, set()  # studio video id -> our channel's upload (site/content/yt-swaps/*.json)


def _yid(t):
    t = (t or "").strip()
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([\w-]{11})", t)
    return m.group(1) if m else (t if re.fullmatch(r"[\w-]{11}", t) else "")


def yt_id(a):
    v = _yid(a.get("trailer"))
    return v if v in BLOCKED else SWAPS.get(v, v)


def read_time(a):
    return max(1, -(-len(re.findall(r"\w+", a["body"])) // 230))


# ---------- layout ----------
def socials(cls="soc", labels=True):
    s = SITE["socials"]; names = {"instagram": "Instagram", "tiktok": "TikTok", "x": "X", "youtube": "YouTube"}
    return "".join(f'<a class="{cls}" href="{E(s[k])}" rel="me noopener" target="_blank" aria-label="{names[k]}">{icon(k)}{names[k] if labels else ""}</a>' for k in names if s.get(k))


def cf_beacon():
    t = (SITE.get("cf_analytics_token") or "").strip()
    return f"""<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "{E(t)}"}}'></script>""" if t else ""


ROBOTS_INDEX = "index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1"
THIN_TAG_MIN = 3  # Roth 2026-12-24: plain tag pages with fewer stories are noindex,follow and left out of the sitemap


def thin_tag(t, arts):
    return t not in HUBS and sum(1 for a in arts if t in a.get("tags", [])) < THIN_TAG_MIN


def page(title, body, *, desc=None, path="/", image=None, kind="website", extra_head="", nav=None, ld=None, doc_title=None, robots=None):
    url = SITE["base_url"].rstrip("/") + path
    desc = desc or SITE["tagline"]; image = image or "/assets/icon-512.png"
    image_abs = image if image.startswith("http") else SITE["base_url"].rstrip("/") + image
    t0 = doc_title or title
    full = t0 if SITE["name"] in t0 else f"{t0} | {SITE['name']}"
    navl = [("/", "Latest")] + [(cat_url(c), c) for c in CORE_CATS] + [("/guides/", "Guides"), ("/contact/", "Contact")]
    navh = "".join(f'<a href="{h}"' + (' aria-current="page"' if nav == h else "") + f">{t}</a>" for h, t in navl)
    lds = ld if isinstance(ld, list) else ([ld] if ld else [])
    ldj = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in lds)
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(full)}</title>
<meta name="description" content="{E(desc)}">
<meta name="robots" content="{robots or ROBOTS_INDEX}">
<link rel="canonical" href="{E(url)}">
<meta name="theme-color" content="#0E0E0E">
<meta property="og:site_name" content="{E(SITE['name'])}"><meta property="og:type" content="{kind}">
<meta property="og:title" content="{E(t0)}"><meta property="og:locale" content="en_US"><meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(url)}"><meta property="og:image" content="{E(image_abs)}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:site" content="@snackablepr"><meta name="twitter:image" content="{E(image_abs)}">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/assets/icon-96.png" type="image/png" sizes="96x96"><link rel="icon" href="/assets/icon-192.png" type="image/png" sizes="192x192"><link rel="apple-touch-icon" href="/assets/icon-180.png">
<link rel="alternate" type="application/rss+xml" title="{E(SITE['name'])}" href="/feed.xml">
<link rel="preload" href="/assets/fonts/anton.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/style.css?v={SITE['_v']}">{extra_head}{ldj}{cf_beacon()}
</head><body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap"><a class="brand" href="/" aria-label="{E(SITE['name'])} home">Snackable PR</a>
<nav class="nav" id="nav" aria-label="Main">{navh}</nav><a class="cta" href="/links/">Follow</a>
<button class="menu" type="button" aria-label="Menu" aria-expanded="false" aria-controls="nav"><span></span><span></span></button></div></header>
<script>{{const m=document.querySelector('.menu'),n=document.getElementById('nav');m.addEventListener('click',()=>{{const o=m.getAttribute('aria-expanded')!='true';m.setAttribute('aria-expanded',o);n.classList.toggle('open',o)}});n.addEventListener('click',e=>{{if(e.target.tagName=='A'){{m.setAttribute('aria-expanded','false');n.classList.remove('open')}}}})}}</script>
<main id="main">{body}</main>
<footer class="foot"><div class="wrap"><span>© {dt.date.today().year} {E(SITE['name'])}. Snackable news for film, TV and gaming.</span>
<nav><a href="/guides/">Guides</a><a href="/topics/">Topics</a><a href="/contact/">Contact</a><a href="/contact/#tip">Send a tip</a><a href="/links/">Links</a><a href="/about/">About</a><a href="/feed.xml">RSS</a></nav></div></footer>
</body></html>"""


def card(a, lead=False):
    c = a["category"]
    return f"""<a class="card{' is-lead' if lead else ''}" href="/news/{a['slug']}/">
<div class="media">{'<span class="play" aria-hidden="true">▶ Trailer</span>' if yt_id(a) else ''}<img src="{E(img_url(a, 'thumb'))}" alt="{E(a.get('image_alt') or plain(a['title']))}" loading="lazy" width="640" height="400"></div>
<span class="kicker">{E(c)}</span><h3 class="display">{title_html(a['title'])}</h3><p>{E(a['dek'])}</p>
<div class="meta"><span>{nice_date(a['_d'])}</span><span>{read_time(a)} min read</span></div></a>"""


def hub_img(h, arts):
    if h.get("image"): return f"/img/{h['image']}"
    pic = next((a for a in arts if a["slug"] == h.get("image_from")), None) or next((a for a in arts if h["tag"] in a.get("tags", [])), None)
    if pic: return img_url(pic)
    v = yt_id(h)
    return f"https://i.ytimg.com/vi/{v}/maxresdefault.jpg" if v else "/assets/icon-512.png"


def vdate(v, fallback=None):
    """VideoObject uploadDate: always a full ISO 8601 datetime with a timezone (Google flags date-only values)."""
    d = v if isinstance(v, dt.datetime) else None
    if d is None and v:
        try: d = parse_date(v if "T" in str(v) else f"{v}T17:00:00+00:00")
        except Exception: d = None
    if d is None: d = fallback if isinstance(fallback, dt.datetime) else dt.datetime.now(dt.timezone.utc)
    if not d.tzinfo: d = d.replace(tzinfo=dt.timezone.utc)
    return d.replace(microsecond=0).isoformat()


def hub_date(h):
    try: return dt.datetime.fromisoformat(h["trailer_date"] + "T17:00:00").replace(tzinfo=dt.timezone.utc)
    except Exception: return h["_u"]


def guide_card(h, arts, trailer=False):
    kick = "Guide · Trailer" if trailer else "Guide"
    play = '<span class="play" aria-hidden="true">▶ Trailer</span>' if yt_id(h) else ""
    href = tag_url(h["tag"]) + ("#trailer" if trailer and yt_id(h) else "")
    meta = f'<span>{nice_date(hub_date(h))}</span><span>Official trailer</span>' if trailer else f'<span>Updated {nice_date(h["_u"])}</span>'
    return f"""<a class="card" href="{href}">
<div class="media">{play}<img src="{E(hub_img(h, arts))}" alt="{E(h.get('image_alt') or plain(h['title']))}" loading="lazy" width="640" height="360"></div>
<span class="kicker">{kick}</span><h3 class="display">{title_html(h['title'])}</h3><p>{E(h.get('dek', ''))}</p>
<div class="meta">{meta}</div></a>"""


def guides_page(arts):
    hs = sorted(HUBS.values(), key=lambda h: h["_u"], reverse=True)
    grid = "".join(guide_card(h, arts) for h in hs) or '<p class="meta">Guides coming soon.</p>'
    body = f"""<div class="wrap"><header class="listhead"><span class="kicker">Guides</span><h1 class="display">Movie &amp; TV <em>guides</em></h1><p>Release dates, cast, box office, reviews, awards and the official trailer for the biggest titles, kept up to date.</p></header>
<div class="grid">{grid}</div></div>{follow_band()}"""
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "Movie & TV Guides", "url": ABS("/guides/"), "description": "Evergreen Snackable PR guides to the biggest movies, shows and games.",
           "mainEntity": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": ABS(tag_url(h["tag"]))} for i, h in enumerate(hs)]}},
          breadcrumbs([("Home", "/"), ("Guides", "/guides/")])]
    return page("Movie & TV Guides", body, path="/guides/", nav="/guides/", ld=ld, desc="Everything to know about the biggest movies, shows and games: release dates, cast, box office, awards and official trailers.",
                image=hub_img(hs[0], arts) if hs else None)


def follow_band():
    return f"""<section class="band"><div class="wrap"><div><h2 class="display">Get the snack before the meal.</h2>
<p>Breaking film, TV and gaming news in seconds, every day.</p></div><div class="socials">{socials()}</div></div></section>"""


def ticker(arts):
    if not arts: return ""
    items = "".join(f'<a href="/news/{a["slug"]}/"><b>{E(a["category"])}</b>{E(plain(a["title"]))}</a>' for a in arts[:8])
    return f'<div class="ticker" aria-label="Latest headlines"><div class="track">{items}{items.replace("<a ", "<a tabindex=\"-1\" aria-hidden=\"true\" ")}</div></div>'


def home_guides(arts):
    hs = sorted(HUBS.values(), key=lambda h: h["_u"], reverse=True)[:4]
    if not hs: return ""
    return f'<div class="sec" style="margin-top:40px"><h2 class="display">Movie <i>guides</i></h2><a class="chip" href="/guides/">All {len(HUBS)} guides →</a></div><div class="grid">{"".join(guide_card(h, arts) for h in hs)}</div>'


GAME_TAGS = {"gaming", "video games", "playstation", "ps5", "xbox", "nintendo", "nintendo switch", "nintendo switch 2", "steam", "pc gaming", "ubisoft",
             "call of duty", "battlefield", "assassin's creed", "pokemon", "pokémon", "halo", "fortnite", "minecraft", "zelda", "mario", "final fantasy", "resident evil", "elden ring", "the elder scrolls"}
GAME_WORDS = re.compile(r"\b(video game|gameplay|launch trailer|game trailer|xbox|playstation|ps5|switch 2|steam|dlc|early access)\b", re.I)


def is_game_trailer(a):
    if not a.get("trailer") and a.get("category") != "Trailers": return False
    if a.get("game") is True or a.get("category") == "Gaming": return True
    return any(t.lower() in GAME_TAGS for t in a.get("tags", [])) or bool(GAME_WORDS.search(a.get("title", "") + " " + a.get("dek", "")))


def lead_ok(a):
    # Roth's rule: the homepage top story is valuable news, never a video game trailer,
    # unless the game is highly talked about (config "hot_games" or spec "lead_ok": true).
    if a.get("lead_ok") is True or not is_game_trailer(a): return True
    hay = (a.get("title", "") + " " + " ".join(a.get("tags", []))).lower()
    return any(g.lower() in hay for g in SITE.get("hot_games", []))


HOME_DESC = "Snackable News serves fast, fresh film, TV and gaming news, trailers and reviews, daily."


def home(arts):
    if not arts:
        body = '<section class="page"><h1 class="display">Fresh news <em>soon.</em></h1></section>' + follow_band()
        return page(SITE["name"], body, nav="/")
    i = next((n for n, a in enumerate(arts) if lead_ok(a)), 0)
    lead, rest = arts[i], arts[:i] + arts[i + 1:]
    cats = CORE_CATS + sorted({a["category"] for a in arts} - set(CORE_CATS))
    chips = '<a class="chip" aria-current="page" href="/">All</a>' + "".join(f'<a class="chip" href="{cat_url(c)}">{E(c)}</a>' for c in cats)
    body = f"""{ticker(arts)}
<div class="wrap"><div class="sec today"><h2 class="display">Today's <i>Snackable News</i></h2></div><a class="lead" href="/news/{lead['slug']}/">
<div class="media"><img src="{E(img_url(lead))}" alt="{E(lead.get('image_alt') or plain(lead['title']))}" width="1600" height="900" fetchpriority="high"></div>
<div><span class="kicker">{E(lead['category'])} · Latest</span><h1 class="display">{title_html(lead['title'])}</h1><p>{E(lead['dek'])}</p>
<div class="meta" style="margin-bottom:20px"><span>{nice_date(lead['_d'])}</span><span>{read_time(lead)} min read</span></div>
<span class="btn">Read the story →</span></div></a>
<div class="sec"><h2 class="display">The <i>feed</i></h2><nav class="filters" aria-label="Categories">{chips}</nav></div>
<div class="grid">{''.join(card(a) for a in rest[:30])}</div>{home_guides(arts)}</div>
{follow_band()}"""
    ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": SITE["name"], "alternateName": ["Snackable News", "SnackablePR"], "url": SITE["base_url"], "description": SITE["tagline"], "publisher": {"@id": SITE["base_url"] + "/#org"}}, org_ld()]
    return page(SITE["name"], body, nav="/", desc=HOME_DESC, image=img_url(lead), ld=ld, doc_title=f"{SITE['name']}: Snackable News for Film, TV & Gaming")


def org_ld():
    return {"@context": "https://schema.org", "@type": "NewsMediaOrganization", "@id": SITE["base_url"] + "/#org", "name": SITE["name"], "alternateName": ["Snackable News", "SnackablePR"], "url": SITE["base_url"],
            "slogan": "Snackable news for film, TV and gaming.", "knowsAbout": ["Film news", "TV news", "Video game news", "Box office", "Movie trailers", "Awards season"],
            "logo": {"@type": "ImageObject", "url": ABS("/assets/icon-512.png"), "width": 512, "height": 512},
            "sameAs": list(SITE["socials"].values()), "description": SITE["description"],
            "publishingPrinciples": ABS("/about/#standards"), "correctionsPolicy": ABS("/about/#standards"),
            "contactPoint": {"@type": "ContactPoint", "contactType": "press", "url": ABS("/contact/")}}


def listing(title_h, kicker, intro, items, path, doc_title, desc, nav=None, crumbs=None, grid_html=None, robots=None):
    grid = grid_html or "".join(card(a) for a in items) or '<p class="meta">No stories here yet. New ones land every day.</p>'
    body = f"""<div class="wrap"><header class="listhead"><span class="kicker">{E(kicker)}</span><h1 class="display">{title_h}</h1><p>{E(intro)}</p></header>
<div class="grid">{grid}</div></div>{follow_band()}"""
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": doc_title, "url": ABS(path), "description": desc,
           "mainEntity": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": ABS(f"/news/{a['slug']}/")} for i, a in enumerate(items[:50])]}}]
    if crumbs: ld.append(breadcrumbs(crumbs))
    return page(doc_title, body, path=path, desc=desc, nav=nav, ld=ld, image=img_url(items[0]) if items else None, robots=robots)


def breadcrumbs(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": ABS(u)} for i, (n, u) in enumerate(items)]}


CAT_INTRO = {"Film": "Movie news, box office records, casting and release dates.", "TV": "TV and streaming news: renewals, premieres, casting and ratings.",
             "Gaming": "Video game news: big reveals, release dates and game-to-screen adaptations.", "Trailers": "Every new official trailer the moment it drops, with what to look for.",
             "Opinion": "Our predictions and takes, clearly labeled as opinion and built on real numbers: festival wins, precursor awards, reviews and box office.", "Box Office": "Opening weekends, records and presales.", "Awards": "Oscars, Globes, Emmys and the whole awards season."}


def category_page(c, arts):
    items = [a for a in arts if a["category"] == c]
    if c == "Trailers":
        mixed = [(a["_d"], card(a)) for a in items] + [(hub_date(h), guide_card(h, arts, trailer=True)) for h in HUBS.values() if yt_id(h) and yt_id(h) not in {yt_id(x) for x in items}]
        mixed.sort(key=lambda x: x[0], reverse=True)
        return listing("New <em>trailers</em>", "Category", CAT_INTRO["Trailers"], items, cat_url(c), "New Movie & TV Trailers",
                       f"{CAT_INTRO['Trailers']} Fast, sourced trailer news from Snackable PR.", nav=cat_url(c), crumbs=[("Home", "/"), (c, cat_url(c))],
                       grid_html="".join(h for _, h in mixed))
    return listing(f"{E(c)} <em>news</em>" if c != "Trailers" else "New <em>trailers</em>", "Category", CAT_INTRO.get(c, f"The latest {c} stories."), items, cat_url(c),
                   f"{c} News" if c != "Trailers" else "New Movie & TV Trailers", f"{CAT_INTRO.get(c, '')} Fast, sourced {c.lower()} news from Snackable PR.".strip(),
                   nav=cat_url(c), crumbs=[("Home", "/"), (c, cat_url(c))])


def topic_page(t, arts):
    items = [a for a in arts if t in a.get("tags", [])]
    h = HUBS.get(t)
    crumbs = [("Home", "/"), ("Guides", "/guides/") if t in HUBS else ("Topics", "/topics/"), (t, tag_url(t))]
    if not h:
        return listing(E(t), "Topic", f"Every Snackable PR story about {t}, newest first.", items, tag_url(t), f"{t}: News & Updates",
                       f"All the latest {t} news: updates, numbers and reactions, sourced and explained by Snackable PR.", crumbs=crumbs,
                       robots="noindex,follow" if thin_tag(t, arts) else None)
    path = tag_url(t)
    hu = max([h["_u"]] + [a["_u"] for a in items])
    facts = "".join(f"<div><dt>{E(k)}</dt><dd>{inline(v)}</dd></div>" for k, v in h.get("facts", []))
    faq = h.get("faq", [])
    faq_h = f'<section class="faq"><h2 class="display">Quick <em>answers</em></h2>{"".join(f"<details open><summary>{E(q.get(chr(113)))}</summary><p>{inline(q.get(chr(97)))}</p></details>" for q in faq)}</section>' if faq else ""
    srcs = "".join(f'<li><a href="{E(x["url"])}" rel="nofollow noopener" target="_blank">{E(x["name"])}</a></li>' for x in h.get("sources", []))
    grid = "".join(card(a) for a in items) or '<p class="meta">Stories coming soon.</p>'
    pic = next((a for a in arts if a["slug"] == h.get("image_from")), items[0] if items else None)
    himg = f"/img/{h['image']}" if h.get("image") else (img_url(pic) if pic else None)
    halt = h.get("image_alt") or (pic.get("image_alt", "") if pic else "")
    hero = f'<figure class="hero"><img src="{E(himg)}" alt="{E(halt)}" width="1600" height="900">' + (f'<figcaption>{E(h["image_credit"])}</figcaption>' if h.get("image_credit") else "") + '</figure>' if himg else ""
    first = next((x.strip() for x in h.get("body", "").split("\n\n") if x.strip() and not x.lstrip().startswith(("#", "!", "-"))), "")
    answer = h.get("summary") or first
    answer_h = f'<section class="answer"><span class="kicker">The short answer</span><p>{inline(answer)}</p></section>' if answer else ""
    tvid = yt_id(h)
    trailer_h = (f'<section class="trailer" id="trailer"><h2 class="display">Watch the <em>trailer</em></h2><figure class="hero"><div class="video" data-id="{tvid}"><button type="button" aria-label="Play {E(h.get("trailer_title") or "trailer")}" style="background-image:url({E(f"https://i.ytimg.com/vi/{tvid}/maxresdefault.jpg")})"><span>▶</span></button></div>'
                 f'<figcaption>{E(h.get("trailer_title") or "Official trailer")}</figcaption></figure></section>' + PLAYER_JS) if tvid else ""
    body = f"""<article><header class="article"><span class="kicker">Guide · Updated <time datetime="{hu.isoformat()}">{nice_date(hu)}</time></span>
<h1 class="display">{title_html(h['title'])}</h1><p class="dek">{E(h.get('dek', ''))}</p></header>
{answer_h}{('<section class="facts"><h2 class="display">Key <em>facts</em></h2><dl>' + facts + '</dl></section>') if facts else ''}{hero}
{trailer_h}<div class="prose">{markdown(h.get('body', ''))}</div>{faq_h}
{('<section class="sources"><h2>Sources</h2><ul>' + srcs + '</ul></section>') if srcs else ''}</article>
<div class="wrap more"><div class="sec"><h2 class="display">Every <i>{E(t)}</i> story</h2></div><div class="grid">{grid}</div></div>{follow_band()}"""
    title = h.get("seo_title") or plain(h["title"])
    desc = h.get("meta_description") or h.get("dek") or f"Everything to know about {t}."
    ld = [{"@context": "https://schema.org", "@type": "WebPage", "name": title, "url": ABS(path), "description": desc, "dateModified": hu.isoformat(),
           "about": {"@type": "Thing", "name": t}, "publisher": {"@id": SITE["base_url"] + "/#org"},
           "speakable": {"@type": "SpeakableSpecification", "cssSelector": [".article h1", ".answer", ".facts"]},
           "mainEntity": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": ABS(f"/news/{a['slug']}/")} for i, a in enumerate(items[:50])]}},
          breadcrumbs(crumbs)]
    ent = entity_ld(h, t, himg, tvid)
    if ent: ld.append(ent)
    if tvid and h.get("trailer_date"):
        ld.append({"@context": "https://schema.org", "@type": "VideoObject", "name": h.get("trailer_title") or f"{t} official trailer",
                   "description": f"Official trailer for {t}.", "thumbnailUrl": [f"https://i.ytimg.com/vi/{tvid}/maxresdefault.jpg"],
                   "uploadDate": vdate(h.get("trailer_date"), h["_u"]), "embedUrl": f"https://www.youtube.com/embed/{tvid}", "contentUrl": f"https://www.youtube.com/watch?v={tvid}"})
    if faq: ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q["q"], "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"[*_]", "", q["a"])}} for q in faq]})
    return page(plain(h["title"]), body, path=path, desc=desc, ld=ld, doc_title=title, image=himg)


ENTITY_TYPES = {"Harry Potter (HBO series)": "TVSeries", "GTA VI": "VideoGame"}


def entity_ld(h, t, img, vid):
    typ = h.get("type") or ENTITY_TYPES.get(t, "Movie")
    f = {k.lower(): plain(v) for k, v in h.get("facts", [])}
    e = {"@context": "https://schema.org", "@type": typ, "name": h.get("name") or t, "url": ABS(tag_url(t)), "description": h.get("dek", "")}
    if img: e["image"] = img if img.startswith("http") else ABS(img)
    d = next((f[k] for k in ("director", "directors", "writer-director") if k in f), None)
    if d and typ == "Movie": e["director"] = [{"@type": "Person", "name": n.strip()} for n in re.split(r",| and ", re.sub(r"\(.*?\)", "", d)) if n.strip()]
    m = re.search(r"([A-Z][a-z]{2,8})\.? (\d{1,2}), (\d{4})", f.get("released", ""))
    if m:
        try: e["datePublished"] = dt.datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date().isoformat()
        except ValueError: pass
    if vid: e["trailer"] = {"@type": "VideoObject", "name": h.get("trailer_title") or f"{t} trailer", "embedUrl": f"https://www.youtube.com/embed/{vid}",
                            "thumbnailUrl": f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg", "uploadDate": vdate(h.get("trailer_date"), h["_u"]), "description": f"Official trailer for {t}."}
    e["sameAs"] = [x["url"] for x in h.get("sources", []) if "wikipedia.org" in x.get("url", "") or "themoviedb.org" in x.get("url", "")]
    return e


def hub_box(a):
    hs = [HUBS[t] for t in a.get("tags", []) if t in HUBS]
    return "".join(f'<a class="hubbox" href="{tag_url(h["tag"])}"><span class="kicker">Guide</span><b>{E(plain(h["title"]))}</b><span>Release date, cast, reviews and every update in one place →</span></a>' for h in hs[:2])


def topics_index(arts):
    from collections import Counter
    cnt = Counter(t for a in arts for t in a.get("tags", []))
    chips = "".join(f'<a class="chip" href="{tag_url(t)}">{E(t)} <span class="n">{n}</span></a>' for t, n in sorted(cnt.items(), key=lambda x: (-x[1], x[0])))
    guides = "".join(f'<a class="hubbox" href="{tag_url(t)}"><span class="kicker">Guide</span><b>{E(plain(h["title"]))}</b><span>{E(h.get("dek", ""))}</span></a>' for t, h in sorted(HUBS.items()))
    guides = f'<h2 class="display" style="margin:10px 0 14px">Guides</h2><div class="hubs">{guides}</div><h2 class="display" style="margin:34px 0 14px">All topics</h2>' if guides else ""
    body = f'<div class="wrap"><header class="listhead"><span class="kicker">Topics</span><h1 class="display">Every <em>topic</em></h1><p>Movies, shows, games and people we cover.</p></header>{guides}<div class="topics">{chips}</div></div>{follow_band()}'
    return page("Topics", body, path="/topics/", desc="Browse Snackable PR stories by movie, show, game and person.")


OPINION_NOTE = '<p class="opnote"><b>Opinion</b> These are Snackable PR\'s predictions and views, not reported facts. We base them on the sourced numbers below.</p>'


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
    kp = a.get("key_points") or []
    short = f'<section class="short"><h2 class="kicker">The short version</h2><ul>{"".join(f"<li>{inline(x)}</li>" for x in kp)}</ul></section>' if kp else ""
    faq = a.get("faq") or []
    faq_h = f'<section class="faq"><h2 class="display">Quick <em>answers</em></h2>{"".join(f"<details><summary>{E(q.get(chr(113)))}</summary><p>{inline(q.get(chr(97)))}</p></details>" for q in faq)}</section>' if faq else ""
    tags = a.get("tags") or []
    tags_h = f'<nav class="tags" aria-label="Topics">{"".join(f"<a class=chip href={tag_url(t)}>{E(t)}</a>" for t in tags)}</nav>' if tags else ""
    upd = f'<span>Updated <time datetime="{a["_u"].isoformat()}">{nice_date(a["_u"])}</time></span>' if (a["_u"] - a["_d"]).total_seconds() > 3600 else ""
    vid = yt_id(a); alt = E(a.get("image_alt") or plain(a["title"]))
    hero = (f'<figure class="hero"><div class="video" data-id="{vid}"><button type="button" aria-label="Play trailer" style="background-image:url({E(img_url(a))})"><span>▶</span></button></div>'
            f'<figcaption>Official trailer{" · " + E(a["image_credit"].replace("Image: ", "")) if a.get("image_credit") else ""}</figcaption></figure>'
            + PLAYER_JS) if vid else \
           f'<figure class="hero"><img src="{E(img_url(a))}" alt="{alt}" width="1600" height="900" fetchpriority="high">{cred}</figure>'

    more = [x for x in arts if x["slug"] != a["slug"]]
    same = [x for x in more if set(x.get("tags", [])) & set(tags)][:3]
    same += [x for x in more if x["category"] == a["category"] and x not in same][:3 - len(same)]
    more = (same + [x for x in more if x not in same])[:3]
    more_h = f'<div class="wrap more"><div class="sec"><h2 class="display">Keep <i>snacking</i></h2></div><div class="grid">{"".join(card(x) for x in more)}</div></div>' if more else ""
    share = f"""<div class="share"><a class="icon-btn" href="https://x.com/intent/post?url={E(SITE['base_url'] + url)}&text={E(plain(a['title']))}" target="_blank" rel="noopener" aria-label="Share on X">{icon('x')}</a>
<button class="icon-btn" type="button" aria-label="Copy link" onclick="navigator.share?navigator.share({{url:location.href,title:document.title}}):navigator.clipboard.writeText(location.href).then(()=>{{this.style.background='#FFD23F'}})"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.6 13.4a1 1 0 0 1 0-1.4l3.5-3.5a1 1 0 1 1 1.4 1.4L12 13.4a1 1 0 0 1-1.4 0Zm-2.8 6.4a4.5 4.5 0 0 1-3.2-7.7l2.5-2.5a1 1 0 1 1 1.4 1.4L6 13.5a2.5 2.5 0 0 0 3.5 3.5l2.5-2.5a1 1 0 1 1 1.4 1.4L11 18.5a4.5 4.5 0 0 1-3.2 1.3Zm8.3-5.8a1 1 0 0 1-.7-1.7L18 9.8A2.5 2.5 0 0 0 14.5 6.3L12 8.8a1 1 0 1 1-1.4-1.4L13.1 5a4.5 4.5 0 1 1 6.3 6.3L17 13.7a1 1 0 0 1-.9.3Z"/></svg></button></div>"""
    body = f"""<article>
<header class="article"><a class="kicker" href="{cat_url(a['category'])}">{E(a['category'])}</a>{OPINION_NOTE if a['category'] == 'Opinion' else ''}
<h1 class="display">{title_html(a['title'])}</h1><p class="dek">{E(a['dek'])}</p>
<div class="byline"><img src="/assets/icon-180.png" alt="" width="38" height="38"><div><strong>Snackable PR Newsroom</strong>
<div class="meta"><span><time datetime="{a['_d'].isoformat()}">{nice_date(a['_d'])}</time></span>{upd}<span>{read_time(a)} min read</span></div></div>{share}</div></header>
{short}{hero}
<div class="prose">{markdown(a['body'])}</div>
{faq_h}{take}{watch}{srcs}{tags_h}{hub_box(a)}
<section class="tipbox"><div><b class="display">Know something we don't?</b><span>Send us a story tip or press release. We read every one.</span></div><a class="btn" href="/contact/#tip">Send a tip →</a></section>
</article>{more_h}{follow_band()}"""
    ld = {"@context": "https://schema.org", "@type": "OpinionNewsArticle" if a["category"] == "Opinion" else "NewsArticle", "headline": seo_title(a)[:110], "alternativeHeadline": plain(a["title"]), "description": a["dek"],
          "articleSection": a["category"], "keywords": tags, "about": [{"@type": "Thing", "name": t} for t in tags], "inLanguage": "en-US",
          "wordCount": len(re.findall(r"\w+", a["body"])), "isAccessibleForFree": True,
          "citation": [s["url"] for s in a.get("sources", []) if s.get("url")],
          "speakable": {"@type": "SpeakableSpecification", "cssSelector": [".article h1", ".article .dek", ".short"]},
          "datePublished": a["_d"].isoformat(), "dateModified": a["_u"].isoformat(), "image": [SITE["base_url"].rstrip("/") + img_url(a)],
          "author": {"@type": "Organization", "name": SITE["name"], "url": SITE["base_url"]},
          "publisher": {"@type": "NewsMediaOrganization", "@id": SITE["base_url"] + "/#org", "name": SITE["name"], "logo": {"@type": "ImageObject", "url": ABS("/assets/icon-512.png")}},
          "mainEntityOfPage": SITE["base_url"].rstrip("/") + url}
    if vid: ld["video"] = {"@type": "VideoObject", "name": plain(a["title"]), "description": a["dek"], "thumbnailUrl": SITE["base_url"].rstrip("/") + img_url(a), "uploadDate": vdate(a["_d"]), "embedUrl": f"https://www.youtube-nocookie.com/embed/{vid}"}
    lds = [ld, breadcrumbs([("Home", "/"), (a["category"], cat_url(a["category"])), (seo_title(a), url)])]
    if faq: lds.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q["q"], "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"[*_]", "", q["a"])}} for q in faq]})
    head = (f'<meta property="article:published_time" content="{a["_d"].isoformat()}"><meta property="article:modified_time" content="{a["_u"].isoformat()}">'
            f'<meta property="article:section" content="{E(a["category"])}">' + "".join(f'<meta property="article:tag" content="{E(t)}">' for t in tags))
    return page(plain(a["title"]), body, desc=a.get("meta_description") or a["dek"], path=url, image=img_url(a), kind="article", extra_head=head, ld=lds, doc_title=seo_title(a))


def links(arts):
    extra = "".join(f'<a class="link" href="{E(l["url"])}"><img src="{E(l.get("image") or "/assets/icon-180.png")}" alt="" loading="lazy"><span><b>{E(l["title"])}</b><small>{E(l.get("note", ""))}</small></span></a>' for l in SITE.get("pinned_links", []))
    latest = "".join(f'<a class="link" href="/news/{a["slug"]}/"><img src="{E(img_url(a, "thumb"))}" alt="" loading="lazy" width="64" height="64"><span><small>{E(a["category"])} · {nice_date(a["_d"])}</small><b>{E(plain(a["title"]))}</b></span></a>' for a in arts[:SITE.get("links_count", 12)])
    body = f"""<section class="lib"><img class="logo" src="/assets/icon-192.png" alt="Snackable PR logo" width="96" height="96">
<h1 class="display">Snackable PR</h1><p class="tag">{E(SITE['tagline'])}</p><div class="socials">{socials(labels=False)}</div>
{('<h2>Pinned</h2>' + extra) if extra else ''}
<h2>Latest stories</h2>{latest or '<p class="meta">Stories coming soon.</p>'}
<a class="link big" href="/">See every story →</a></section>"""
    return page("Links", body, path="/links/", desc="Every Snackable PR story, plus where to follow us.", nav="/links/")


ABOUT_FAQ = [
    ("What is snackable news?", "Snackable news is news cut down to the essentials, like the headline, the key number and why it matters, so you can take it in within seconds. Snackable PR publishes snackable news about film, TV and gaming."),
    ("What is Snackable PR?", "Snackable PR is an entertainment news brand. It posts bite-sized film, TV and gaming news on Instagram, TikTok, YouTube Shorts and X (@snackablepr), with sourced deep dives at snackablepr.com."),
    ("Where can I get snackable entertainment news?", "Follow @snackablepr on Instagram, TikTok, YouTube and X for quick posts and reels, or read the full stories at snackablepr.com."),
    ("Is Snackable PR news sourced?", "Yes. Every story is checked against a tier-1 trade outlet or an official announcement, and each article links its sources."),
]


def about():
    body = f"""<section class="page"><span class="kicker">About</span><h1 class="display">Snackable news, <em>done right.</em></h1>
<p>Snackable PR is <strong>snackable news</strong> for film, TV and gaming. We serve up the biggest film, TV and gaming stories as fast, punchy posts and reels, then goes deeper here: the numbers, the context and what it means.</p>
<h2 class="display" id="snackable-news" style="font-size:38px;margin-top:40px">What is <em>snackable news?</em></h2>
<p><strong>Snackable news</strong> is news cut down to the part you need: the headline, the key number and why it matters, in a post or reel you can take in within seconds. Snackable PR does snackable news for entertainment. Every story starts as a quick bite on Instagram, TikTok, YouTube Shorts and X, then gets a full, sourced deep dive on <a href="/">snackablepr.com</a> for anyone who wants more.</p>
<h2 class="display" style="font-size:38px;margin-top:40px">Quick <em>answers</em></h2>
{"".join(f"<details open><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in ABOUT_FAQ)}
<h2 class="display" id="standards" style="font-size:38px;margin-top:40px">Editorial <em>standards</em></h2>
<p>Every story is checked against at least one tier-1 trade outlet (Variety, Deadline, The Hollywood Reporter, IndieWire, Rolling Stone) or an official studio, network or publisher announcement, and we link those sources at the end of each article. Quotes are reproduced exactly. Opinion is kept to the clearly labeled "Our take" box and the Opinion section, where every piece is marked as opinion.</p>
<p>We don't publish unconfirmed rumors as fact. If we get something wrong, we correct it on the page and note the update time. Spotted a mistake? <a href="/contact/">Tell us</a> and we'll fix it fast.</p>
<div class="socials" style="margin-top:28px">{socials()}</div></section>"""
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in ABOUT_FAQ]}
    return page("About Snackable PR: Snackable News for Film, TV & Gaming", body, path="/about/", nav="/about/", ld=[org_ld(), {"@context": "https://schema.org", "@type": "AboutPage", "url": ABS("/about/"), "name": "About Snackable PR", "about": {"@id": SITE["base_url"] + "/#org"}}, faq_ld],
                desc="Snackable PR is snackable news for film, TV and gaming: bite-sized posts and reels plus sourced deep dives. What snackable news is, and how we report it.")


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


def sitemap(arts, extra):
    b = SITE["base_url"].rstrip("/")
    latest = arts[0]["_u"] if arts else None
    urls = [("/", latest), ("/links/", latest), ("/about/", None), ("/contact/", None), ("/topics/", latest), ("/guides/", max([h["_u"] for h in HUBS.values()], default=None))] + [(u, d) for u, d in extra] + [(f"/news/{a['slug']}/", a["_u"]) for a in arts]
    def img(u):
        a = next((x for x in arts if u == f"/news/{x['slug']}/"), None)
        return f"<image:image><image:loc>{E(ABS(img_url(a)))}</image:loc></image:image>" if a else ""
    return '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">' + "".join(
        f"<url><loc>{b}{u}</loc>" + (f"<lastmod>{d.isoformat()}</lastmod>" if d else "") + img(u) + "</url>" for u, d in urls) + "</urlset>"


def news_sitemap(arts):
    now = dt.datetime.now(dt.timezone.utc)
    recent = [a for a in arts if (now - a["_d"]).total_seconds() < 2 * 86400][:1000]
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' + "".join(
        f"<url><loc>{ABS('/news/' + a['slug'] + '/')}</loc><news:news><news:publication><news:name>{E(SITE['name'])}</news:name><news:language>en</news:language></news:publication>"
        f"<news:publication_date>{a['_d'].isoformat()}</news:publication_date><news:title>{E(seo_title(a))}</news:title></news:news></url>" for a in recent) + "</urlset>")


def robots():
    b = SITE["base_url"].rstrip("/")
    bots = ["Googlebot", "Googlebot-News", "Google-Extended", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "GPTBot", "PerplexityBot", "Perplexity-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "Applebot", "Applebot-Extended", "DuckDuckBot", "Amazonbot", "meta-externalagent", "CCBot"]
    return "".join(f"User-agent: {x}\nAllow: /\n\n" for x in bots) + f"User-agent: *\nAllow: /\n\nSitemap: {b}/sitemap.xml\nSitemap: {b}/news-sitemap.xml\n"


def llms(arts):
    b = SITE["base_url"].rstrip("/")
    lines = [f"# {SITE['name']}", "", f"> {SITE['description']}", "",
             "Snackable PR is snackable news for film, TV and gaming (also searched as Snackable News). It publishes short, sourced deep dives on film, TV and gaming news, each linking the trade outlets or official announcements it relies on. Opinion appears only in a labeled 'Our take' section and in clearly marked Opinion articles.", "",
             "## Sections", "", *[f"- [{c if c == 'Opinion' else c + ' news'}]({b}{cat_url(c)})" for c in CORE_CATS], f"- [All guides]({b}/guides/)", f"- [All topics]({b}/topics/)", f"- [Full text of guides and stories]({b}/llms-full.txt)", f"- [About and editorial standards]({b}/about/)", f"- [Contact, press and tips]({b}/contact/)", f"- [RSS feed]({b}/feed.xml)", "",
             *(["## Guides", "", *[f"- [{h.get('seo_title') or plain(h['title'])}]({b}{tag_url(t)}): {h.get('dek', '')}" for t, h in sorted(HUBS.items())], ""] if HUBS else []),
             "## Latest stories", "", *[f"- [{seo_title(a)}]({b}/news/{a['slug']}/): {a['dek']}" for a in arts[:60]]]
    return "\n".join(lines) + "\n"


def llms_full(arts):
    b = SITE["base_url"].rstrip("/")
    out = [f"# {SITE['name']}: full text", "", f"> {SITE['description']} Every guide and story below links its sources. Pieces in the Opinion category are clearly marked predictions, not reported facts.", ""]
    for t, h in sorted(HUBS.items()):
        out += [f"## Guide: {plain(h['title'])}", f"URL: {b}{tag_url(t)}", f"Updated: {h['_u'].date().isoformat()}", "", h.get("dek", ""), ""]
        out += [f"- {k}: {plain(v)}" for k, v in h.get("facts", [])] + [""]
        out += [h.get("body", ""), ""] + [f"Q: {plain(q['q'])}\nA: {plain(q['a'])}\n" for q in h.get("faq", [])]
        out += ["Sources: " + ", ".join(x["url"] for x in h.get("sources", [])), "", "---", ""]
    for a in arts[:200]:
        out += [f"## {'Opinion: ' if a['category'] == 'Opinion' else ''}{plain(a['title'])}", f"URL: {b}/news/{a['slug']}/", f"Published: {a['_d'].date().isoformat()} | Category: {a['category']}", "", a["dek"], ""]
        out += [f"- {plain(x)}" for x in a.get("key_points") or []] + [""]
        out += [re.sub(r"^!stat .*$", "", a["body"], flags=re.M), ""] + [f"Q: {plain(q['q'])}\nA: {plain(q['a'])}\n" for q in a.get("faq") or []]
        out += ["Sources: " + ", ".join(x["url"] for x in a.get("sources", []) if x.get("url")), "", "---", ""]
    return "\n".join(out) + "\n"


IMG_VER = {}  # file name -> short content hash, appended as ?v= so browsers never reuse a stale cached copy (or a cached 404)


def _imgv(m):
    v = IMG_VER.get(m.group(1))
    return f"/img/{m.group(1)}?v={v}" if v else m.group(0)


def write(out, rel, text):
    if IMG_VER and rel.endswith((".html", ".xml")): text = re.sub(r"/img/([\w.-]+\.(?:jpe?g|png|webp|gif))(?![?\w.-])", _imgv, text)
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
    global IMG_FILES
    IMG_FILES = set(imgs)
    ours = set(SWAPS.values())
    todo = {}
    for x in list(arts) + list(HUBS.values()):
        v = _yid(x.get("trailer"))
        if v and v not in SWAPS and v not in ours and v not in BLOCKED: todo.setdefault(v, []).append(x.get("slug") or x.get("tag"))
    for v, where in sorted(todo.items()): print(f"TODO upload to our channel: https://www.youtube.com/watch?v={v} used by {', '.join(where)}", file=sys.stderr)
    for a in arts:
        im = a.get("image") or ""
        if im and not im.startswith("http") and im not in IMG_FILES: print("WARN missing image", im, "for", a["slug"], file=sys.stderr)
    for t, h in HUBS.items():
        if h.get("image") and h["image"] not in IMG_FILES: print("WARN missing hub image", h["image"], "for", t, file=sys.stderr); h.pop("image")
    if os.path.isdir(o.out): shutil.rmtree(o.out)
    shutil.copytree(os.path.join(HERE, "assets"), os.path.join(o.out, "assets"), ignore=shutil.ignore_patterns("icons.json"))
    os.makedirs(os.path.join(o.out, "img"))
    for f, p in imgs.items():
        shutil.copy2(p, os.path.join(o.out, "img", f))
        IMG_VER[f] = hashlib.sha1(open(p, "rb").read()).hexdigest()[:8]
    write(o.out, "index.html", home(arts))
    for a in arts: write(o.out, f"news/{a['slug']}/index.html", article(a, arts))
    write(o.out, "links/index.html", links(arts))
    write(o.out, "about/index.html", about())
    write(o.out, "contact/index.html", contact())
    write(o.out, "404.html", notfound())
    write(o.out, "feed.xml", feed(arts))
    cats = CORE_CATS + sorted({a["category"] for a in arts} - set(CORE_CATS))
    extra = []
    for c in cats:
        write(o.out, cat_url(c).strip("/") + "/index.html", category_page(c, arts))
        items = [a for a in arts if a["category"] == c]; extra.append((cat_url(c), items[0]["_u"] if items else None))
    tags = sorted({t for a in arts for t in a.get("tags", [])} | set(HUBS))
    for t in tags:
        write(o.out, tag_url(t).strip("/") + "/index.html", topic_page(t, arts))
        if thin_tag(t, arts): continue
        extra.append((tag_url(t), max([a["_u"] for a in arts if t in a.get("tags", [])] + ([HUBS[t]["_u"]] if t in HUBS else []))))
    write(o.out, "topics/index.html", topics_index(arts))
    write(o.out, "guides/index.html", guides_page(arts))
    write(o.out, "sitemap.xml", sitemap(arts, extra))
    write(o.out, "news-sitemap.xml", news_sitemap(arts))
    write(o.out, "robots.txt", robots())
    shutil.copy(os.path.join(HERE, "assets", "favicon.ico"), os.path.join(o.out, "favicon.ico"))
    write(o.out, "llms.txt", llms(arts))
    write(o.out, "llms-full.txt", llms_full(arts))
    if SITE.get("indexnow_key"): write(o.out, f"{SITE['indexnow_key']}.txt", SITE["indexnow_key"])
    write(o.out, "_headers", "/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n/img/*\n  Cache-Control: public, max-age=604800\n/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n")
    write(o.out, "_redirects", "/link /links/ 301\n/bio /links/ 301\n")
    print(f"built {len(arts)} articles, {len(imgs)} images -> {o.out}")


if __name__ == "__main__":
    main()
