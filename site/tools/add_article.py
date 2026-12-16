#!/usr/bin/env python3
"""Add (or update) a snackablepr.com deep-dive article and push it. The site rebuilds itself
within ~15 minutes (GitHub Action "site" collects site/content from every branch).

usage: python3 -I add_article.py <spec.json> [--repo DIR] [--no-push]
       python3 -I add_article.py --patch <slug> --social instagram=URL [--social tiktok=URL ...] [--repo DIR]

spec.json keys (see site/README.md for the writing rules):
  title (str, wrap 1-2 words in *stars* for the yellow accent), dek (1 sentence), category (Film|TV|Gaming|Music|Box Office|Streaming|Awards),
  body (markdown-lite: paragraphs, "## Heading", "> pull quote", "- list", "!stat VALUE | label", **bold**, [link](url)),
  take (optional, 1-3 sentences, our opinion), sources [{name,url}], social {instagram,tiktok,x,youtube},
  image_src (local path or https URL of a CLEAN photo, no baked-in text; >= 1600px wide ideally), image_alt, image_credit,
  focus_y (optional 0..1, vertical crop focus, default 0.35), slug (optional), date (optional ISO, default now).
  SEO/AEO (see README): seo_title, tags [entities], key_points [3 bullets], faq [{q,a}], meta_description (optional).
  TRAILER DROPS: category "Trailers" + trailer (official YouTube URL or 11-char id from the studio's channel). The page
  embeds the official video (click to play); image_src may be omitted (uses the trailer's YouTube thumbnail).
Pushes to the repo's CURRENT branch (each session's own claude/* branch is fine).
"""
import argparse, datetime as dt, io, json, os, re, subprocess, sys, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("spec", nargs="?")
ap.add_argument("--repo", default="/home/user/snackablepr-media")
ap.add_argument("--no-push", action="store_true")
ap.add_argument("--patch")
ap.add_argument("--social", action="append", default=[])
o = ap.parse_args()
C = os.path.join(o.repo, "site", "content")
os.makedirs(os.path.join(C, "articles"), exist_ok=True); os.makedirs(os.path.join(C, "img"), exist_ok=True)


def git(*a, check=True):
    return subprocess.run(["git", "-C", o.repo, *a], check=check, capture_output=True, text=True)


def push(msg, paths):
    git("add", *paths)
    if not git("diff", "--cached", "--quiet", check=False).returncode: print("nothing to commit"); return
    git("commit", "-q", "-m", msg)
    if o.no_push: print("committed (not pushed)"); return
    br = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    for i in range(4):
        r = git("push", "-q", "-u", "origin", br, check=False)
        if r.returncode == 0: print("pushed to", br); return
        if "rejected" in r.stderr:
            git("pull", "-q", "--no-rebase", "--no-edit", "origin", br, check=False)
        time.sleep(2 ** (i + 1))
    sys.exit("push failed: " + r.stderr[-400:])


def find_article(slug):
    p = os.path.join(C, "articles", slug + ".json")
    if os.path.exists(p): return p
    # article may live on another branch: copy it over so the patch wins (newer "updated")
    git("fetch", "-q", "origin", check=False)
    for ref in git("for-each-ref", "--format=%(refname)", "refs/remotes/origin").stdout.split():
        r = git("show", f"{ref}:site/content/articles/{slug}.json", check=False)
        if r.returncode == 0: open(p, "w").write(r.stdout); return p
    sys.exit(f"article {slug} not found")


now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
if o.patch:
    p = find_article(o.patch); a = json.load(open(p))
    a.setdefault("social", {})
    for kv in o.social:
        k, _, v = kv.partition("="); a["social"][k.strip()] = v.strip()
    a["updated"] = now.isoformat().replace("+00:00", "Z")
    json.dump(a, open(p, "w"), indent=1, ensure_ascii=False)
    push(f"site: update {o.patch}", [p]); print(f"https://snackablepr.com/news/{o.patch}/"); sys.exit()

S = json.load(open(o.spec))
if S.get("trailer") and not S.get("image_src"):
    m = re.search(r"(?:v=|youtu\.be/|embed/)([\w-]{11})", S["trailer"]); vid = m.group(1) if m else S["trailer"]
    S["image_src"] = f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg"
for k in ("title", "dek", "category", "body", "sources", "image_src"):
    if not S.get(k): sys.exit(f"spec missing {k}")
for k in ("seo_title", "tags", "key_points"):
    if not S.get(k): print(f"warning: no {k} (SEO): see README", file=sys.stderr)
if S.get("seo_title") and len(S["seo_title"]) > 70: print("warning: seo_title over 70 chars gets cut in Google", file=sys.stderr)
if len(re.findall(r"\w+", S["body"])) < (100 if S.get("trailer") else 150): sys.exit("body too short: a deep dive needs 250-700 words (trailer drops 120-400)")
slug = S.get("slug") or re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", re.sub(r"[*'’]", "", S["title"].lower()))).strip("-")[:70].rstrip("-")
if os.path.exists(os.path.join(C, "articles", slug + ".json")) and not S.get("slug"): slug += now.strftime("-%m%d")

from PIL import Image, ImageOps
src = S["image_src"]
raw = urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read() if src.startswith("http") else open(src, "rb").read()
im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
fy = float(S.get("focus_y", 0.35))
def crop(w, h):
    r = max(w / im.width, h / im.height); t = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
    x = (t.width - w) // 2; y = int((t.height - h) * fy); return t.crop((x, y, x + w, y + h))
if im.width < 1200: print(f"warning: image only {im.width}px wide, will look soft", file=sys.stderr)
hero, thumb = os.path.join(C, "img", slug + ".jpg"), os.path.join(C, "img", slug + "-thumb.jpg")
crop(1600, 900).save(hero, quality=84, optimize=True, progressive=True)
crop(640, 400).save(thumb, quality=80, optimize=True, progressive=True)

a = {k: S[k] for k in ("title", "dek", "category", "body", "take", "sources", "social", "image_alt", "image_credit", "trailer", "seo_title", "meta_description", "tags", "key_points", "faq") if S.get(k)}
a.update(slug=slug, date=S.get("date") or now.isoformat().replace("+00:00", "Z"), image=slug + ".jpg")
ap_ = os.path.join(C, "articles", slug + ".json")
json.dump(a, open(ap_, "w"), indent=1, ensure_ascii=False)

# validate: the build must succeed with this article
builder = os.path.join(o.repo, "site", "build.py")
if not os.path.exists(builder):  # this branch has no site code: borrow it from main (or the site branch)
    import shutil, tarfile
    shutil.rmtree("/tmp/sp-builder", ignore_errors=True); os.makedirs("/tmp/sp-builder")
    for ref in ("origin/main", "origin/claude/project-thread-8byloz"):
        git("fetch", "-q", "origin", ref.split("/", 1)[1], check=False)
        r = subprocess.run(f"git -C {o.repo} archive FETCH_HEAD site | tar -x -C /tmp/sp-builder", shell=True, capture_output=True)
        if os.path.exists("/tmp/sp-builder/site/build.py"): break
    builder = "/tmp/sp-builder/site/build.py"
r = subprocess.run([sys.executable, "-I", builder, "--out", "/tmp/sp-site-check", "--content", C], capture_output=True, text=True)
if r.returncode: sys.exit("build failed:\n" + r.stderr[-800:])
push(f"site: {slug}", [ap_, hero, thumb])
print(f"https://snackablepr.com/news/{slug}/")
