# Free news + trailer watcher for Snackable PR (runs in GitHub Actions, costs no Claude credits).
# Polls the trade RSS feeds and studio YouTube channels, scores each new item, and wakes Claude
# (POST to a scheduled task's API "fire" URL) only when something qualifies:
#   - any new official trailer on a watched studio/publisher channel (YouTube trailer feed, rule 16f)
#   - trade news that scores >= FIRE_SCORE (hot franchise + big event, or the same story on 2+ trades)
# Qualifying items are batched: at most one wake per MIN_GAP_MIN minutes (60), none 3-7 AM ET (held until 7).
# usage: python3 watch.py [--state state.json] [--dry-run] [--since-hours N]
# Wake route: a comment on the open PR titled "News watch inbox ..." (GITHUB_TOKEN; the growth session is
# subscribed to it), else FIRE_URL + FIRE_TOKEN. With no route, pending items are kept and retried.
import json, os, re, sys, time, email.utils, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

FEEDS = {"Deadline": "https://deadline.com/feed/", "Variety": "https://variety.com/feed/",
         "THR": "https://www.hollywoodreporter.com/feed/", "Rolling Stone": "https://www.rollingstone.com/tv-movies/feed/",
         "IndieWire": "https://www.indiewire.com/feed/", "Variety Gaming": "https://variety.com/v/gaming/feed/",
         "IGN": "https://feeds.feedburner.com/ign/all", "GameSpot": "https://www.gamespot.com/feeds/news/",
         "Polygon": "https://www.polygon.com/rss/index.xml"}
# Kept in sync with /mnt/project-files/growth/feeds.py (studio/streamer/publisher channels).
YT = {"Marvel": "UCvC4D8onUfXzvjTOM-dBfEA", "Lionsgate": "UCJ6nMHaJPZvsJ-HmUmj1SeA", "Warner Bros": "UCjmJDM5pRKbUlVIzDYYWb6g",
      "Universal": "UCq0OueAsdxH6b8nyAspwViw", "Sony Pictures": "UCz97F7dMxBNOfGYu3rx8aCw", "Paramount": "UCF9imwPMSGz4Vq1NiTWCC7g",
      "20th Century": "UC2-BeLxzUBSs0uSrmzWhJuQ", "Disney": "UCyQWPkU7yKh79EAsp9cLJAA", "Netflix": "UCWOA1ZGywLbqmigxE4Qlvuw",
      "A24": "UCuPivVjnfNo4mb3Oog_frZg", "Amazon MGM": "UCf5CjDJvsFvtVIhkfmKAwAA", "Apple TV": "UC1Myj674wRVXB9I4c6Hm5zA",
      "HBO": "UCVTQuK2CaWaTgSsoNkn5AiQ", "Prime Video": "UCQJWtTnAHhEG5w4uN0udnUQ", "Focus": "UCU4SM3j_9TNWaSu8KdGV50g",
      "NEON": "UCpy5dRhZd-JbZP4NsrnLt1w", "Searchlight": "UCor9rW6PgxSQ9vUPWQdnaYQ", "DreamWorks": "UCQgPEjz0kAAuobE4qYPV9zg",
      "Pixar": "UC_IRYSp4auq7hKLvziWVH6w", "Rockstar": "UC6VcWc1rAoWdBCM0JxrRQ3A", "PlayStation": "UC-2Y8dQb0S6DtpxNgAKoJKA",
      "Xbox": "UCjBp_7RuDBUYbd1LegWEJ8g", "Nintendo": "UCGIY_O-8vW4rfX98KlMkvRg", "Call of Duty": "UC9YydG57epLqxA9cTzZXSeQ",
      "MUBI": "UCb6-VM5UQ4Czj_d3m9EPGfg", "Blumhouse": "UCCEfOHkckMXnoZQAjUZsMig", "Legendary": "UCAVadSTSh382kte-fQHqMNw",
      "Crunchyroll": "UC6pGDc4bFGD1_36IKv3FnYg", "Hulu": "UCE5mQnNl8Q4H2qcv4ikaXeA", "Peacock": "UCPgMAS8woHJ_o_OZdTR7kcQ",
      "Paramount+": "UCrRttZIypNTA1Mrfwo745Sg", "Disney+": "UCIrgJInjLS2BhlHOMDW7v0g", "Star Wars": "UCZGYJFUizSax-yElQaFDp5Q",
      "Lucasfilm": "UCnwY6fAhE3ePu0F2nMP-DLg", "DC": "UCiifkYAs_bq1pt_zbNAzYGg", "Sony Pictures Classics": "UCruD_lL-5fmllpKMSL-yCyQ",
      "Bleecker Street": "UCR9tZSg_1UezSnHhVrC68ZA", "Roadside Attractions": "UCeWcRKRM54EAK2Dl-klMGAw", "Magnolia": "UCneoi6WTgRjMh4otvpwzv8w",
      "Warner Bros TV": "UCS1MgGMoPaagPOzV1EHknhw", "Illumination": "UCq7OHvWO6Z3u-LztFdrcU-g", "Disney Animation": "UC_976xMxPgzIa290Hqtk-9g",
      "Bandai Namco": "UCqly9F4Fr_jf2Y1Cy5hacRg", "Ubisoft": "UC0KU8F9jJqSLS11LRXvFWmg", "Electronic Arts": "UCIHBybdoneVVpaQK7xMz1ww",
      "Capcom": "UCyuEAZQzRqhcaLZvQd9ZUNA", "Square Enix": "UC6SmH9mR82nj28_NNg_rZvA", "Sega": "UCxnhz2xNGQfn1NNvcyyyYtg",
      "Bethesda": "UCvZHe-SP3xC7DdOk4Ri8QBw", "Activision": "UCCQG5JrW3y59-ye8tSPAebw", "WB Games": "UCHqAOjD1bj-PvtPcK8qDFMQ",
      "Blizzard": "UC3GriadTkHBnfgd2UFETGOA", "Rotten Tomatoes Trailers": "UCi8e0iOVk1fEOogdfu4YgfA", "IGN": "UCKy1dAqELo0zrOtPkf0eTMw"}
AGGREGATORS = {"Rotten Tomatoes Trailers", "IGN"}
TRAILER_RE = re.compile(r"trailer|teaser|first look|official reveal|announcement", re.I)
TRADES = {"Deadline", "Variety", "THR", "Rolling Stone", "IndieWire"}

# Scoring. Tune here; every wake costs credits, every miss costs speed.
HOT = re.compile(r"\b(marvel|avengers|spider-?man|x-men|batman|superman|man of tomorrow|dc studios|james gunn|star wars|mandalorian|"
                 r"dune|harry potter|hogwarts|lord of the rings|gollum|stranger things|squid game|wednesday|the last of us|"
                 r"house of the dragon|game of thrones|euphoria|the bear|white lotus|severance|zelda|mario|pokemon|"
                 r"gta|grand theft auto|call of duty|minecraft|fortnite|playstation|ps6|nintendo switch|xbox|"
                 r"james bond|007|jurassic|fast & furious|mission: impossible|toy story|frozen|pixar|shrek|"
                 r"taylor swift|beyonc[eé]|zendaya|timoth[eé]e chalamet|sydney sweeney|margot robbie|tom cruise|"
                 r"pedro pascal|ryan gosling|barbie|nolan|tarantino|oscars?|academy awards?|golden globes?|emmys?|"
                 r"box office record|record opening|biggest opening)\b", re.I)
EVENT = re.compile(r"\b(trailer|teaser|first look|first-look|record|opening|box office|release date|delay(?:ed|s)?|pushed|"
                   r"moves? (?:up|to)|sequel|prequel|spinoff|spin-off|reboot|cast(?:s|ing)? (?:as|in)|to play|to star|joins|"
                   r"greenlit|green-?lights?|renew(?:ed|s)|cancel(?:ed|led|s)|nominations?|nominees?|wins?|winners?|"
                   r"reveal(?:ed|s)?|announced?|confirms?|exits?|quits?|fired|replaces?|set to direct|in talks|teases?)\b", re.I)
GUARD = re.compile(r"\b(dies|died|dead at|death of|obituary|passed away|arrested|charged|sued|lawsuit|accus(?:ed|es|ation)|"
                   r"allegations?|abuse|assault|rumou?r|leak(?:ed|s)?|reportedly)\b", re.I)
STOP = set("the a an and or of to in on for with at by from as is are be its it this that new first after over into about "
           "says said will has have how why what who season series film movie movies show tv official trailer teaser review "
           "exclusive watch first look video update year years more than just gets get".split())
FIRE_SCORE = 5
MIN_GAP_MIN = 60          # urgent news (score >= 7) skips the gap
QUIET_ET = (3, 7)          # no wakes 03:00-06:59 ET; items wait until 7
TRAILERS_PER_DAY = 6       # YouTube trailer cap (rule 16f); trailers past it are sent only with the next wake or a 2-h digest
MAX_AGE_H = 3              # only news first published within the last 3 h is fireable (freshness rule)
TZ = ZoneInfo("America/New_York")
INBOX_TITLE = "News watch inbox"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (feed reader)"})
    return ET.fromstring(urllib.request.urlopen(req, timeout=20).read())


def toks(title):
    return {w.lower() for w in re.findall(r"[A-Za-z0-9'’:-]{3,}", title) if w.lower().strip("'’:-") not in STOP}


def collect(since, yt_since):
    items, errors = [], []
    for src, url in FEEDS.items():
        try:
            root = fetch(url)
        except Exception as e:
            errors.append(f"{src}: {e}"); continue
        for it in root.iter("item"):
            d = it.findtext("pubDate")
            try:
                t = email.utils.parsedate_to_datetime(d).timestamp() if d else 0
            except Exception:
                t = 0
            if t > since:
                items.append({"t": t, "src": src, "title": (it.findtext("title") or "").strip(),
                              "link": (it.findtext("link") or "").strip(), "kind": "news"})
    A = "{http://www.w3.org/2005/Atom}"
    for src, cid in YT.items():
        time.sleep(0.2)
        try:
            root = fetch("https://www.youtube.com/feeds/videos.xml?channel_id=" + cid)
        except Exception as e:
            errors.append(f"YT {src}: {e}")
            if "429" in str(e) or "503" in str(e):
                errors.append("YT throttled, rest skipped"); break
            continue
        for en in root.iter(A + "entry"):
            title = en.findtext(A + "title") or ""
            ln = en.find(A + "link"); href = ln.get("href") if ln is not None else ""
            if not TRAILER_RE.search(title) or "#shorts" in title.lower() or "/shorts/" in href:
                continue   # vertical promos are not 16:9 trailers (rule 16f)
            if src in AGGREGATORS and not re.search(r"official (trailer|teaser)|teaser trailer", title, re.I):
                continue
            t = datetime.fromisoformat(en.findtext(A + "published")).timestamp()
            if t > yt_since:
                items.append({"t": t, "src": src, "title": title.strip(), "link": href,
                              "kind": "trailer"})
    return items, errors


def score(item, recent):
    """recent = news items from the last few hours (all outlets) used for cross-outlet consensus."""
    if item["kind"] == "trailer":
        return 10, ["official trailer on " + item["src"] + " YouTube"]
    title, s, why = item["title"], 0, []
    if HOT.search(title):
        s += 2; why.append("hot: " + HOT.search(title).group(0))
    if EVENT.search(title):
        s += 1; why.append("event: " + EVENT.search(title).group(0))
    mine = toks(title)
    norm = lambda x: "Variety" if x == "Variety Gaming" else x
    outlets = {norm(item["src"])}
    for o in recent:
        if o["link"] != item["link"] and norm(o["src"]) not in outlets and o["src"] in TRADES | {"Variety Gaming", "IGN", "GameSpot", "Polygon"}:
            shared = mine & toks(o["title"])
            if len(shared) >= 3 or (len(shared) >= 2 and any(w[0].isdigit() or len(w) >= 7 for w in shared)):
                outlets.add(norm(o["src"]))
    if len(outlets) >= 3:
        s += 3; why.append("on " + ", ".join(sorted(outlets)))
    elif len(outlets) == 2:
        s += 2; why.append("on " + ", ".join(sorted(outlets)))
    guard = GUARD.search(title)
    if guard:
        why.append("GUARDRAIL: " + guard.group(0) + " (ask Roth first)")
        if len(outlets) < 3:
            s = min(s, FIRE_SCORE - 1)   # sensitive stories only wake Claude when widely reported
    return s, why


def gh(method, path, body=None):
    req = urllib.request.Request("https://api.github.com/repos/" + os.environ["GITHUB_REPOSITORY"] + path,
                                 json.dumps(body).encode() if body is not None else None,
                                 {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": "application/vnd.github+json",
                                  "Content-Type": "application/json"}, method=method)
    return json.loads(urllib.request.urlopen(req, timeout=30).read() or b"null")


def fire(text, dry):
    """Wake Claude. Preferred: comment on the open "News watch inbox" PR, which the growth session is
    subscribed to (needs only GitHub's built-in token). Fallback: a scheduled task's API fire URL."""
    url, tok = os.environ.get("FIRE_URL"), os.environ.get("FIRE_TOKEN")
    if dry:
        print("DRY RUN: would wake Claude with:\n" + text); return True
    try:
        if os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY"):
            prs = [p for p in gh("GET", "/pulls?state=open&per_page=100") if p["title"].startswith(INBOX_TITLE)]
            if prs:
                c = gh("POST", f"/issues/{prs[0]['number']}/comments", {"body": text[:60000]})
                print("posted to inbox PR", prs[0]["number"], c.get("html_url")); return True
            print("no open inbox PR titled", repr(INBOX_TITLE), file=sys.stderr)
        if url and tok:
            body = json.dumps({"text": text[:60000]}).encode()
            req = urllib.request.Request(url, body, {"Authorization": "Bearer " + tok, "Content-Type": "application/json",
                                                     "anthropic-beta": "experimental-cc-routine-2026-04-01",
                                                     "anthropic-version": "2023-06-01"})
            r = urllib.request.urlopen(req, timeout=30)
            print("fired:", r.status, r.read()[:300]); return True
    except Exception as e:
        print("WAKE FAILED:", e, getattr(e, "read", lambda: b"")()[:300], file=sys.stderr); return False
    print("NO WAKE ROUTE (no inbox PR, no FIRE_TOKEN): would have sent:\n" + text, file=sys.stderr)
    return False


def main():
    args = sys.argv[1:]
    path = args[args.index("--state") + 1] if "--state" in args else "state.json"
    dry = "--dry-run" in args
    now = time.time()
    st = json.load(open(path)) if os.path.exists(path) else {}
    if "--since-hours" in args:
        st = {"last": now - float(args[args.index("--since-hours") + 1]) * 3600}
    last = st.get("last", now - 1800)
    yt_last = max(st.get("yt_last", last), now - 12 * 3600)
    seen = st.get("seen", {})                     # link -> time first seen (dedupe across reruns)
    recent = [r for r in st.get("recent", []) if r["t"] > now - 4 * 3600]
    pending = [p for p in st.get("pending", []) if p["t"] > now - (12 if p["kind"] == "trailer" else MAX_AGE_H) * 3600]

    done = st.get("done", {})                      # links already sent in a wake (never re-sent)
    items, errors = collect(last - 600, yt_last - 600)   # 10 min overlap for late-indexed items; dedupe by link
    yt_failed = any(e.startswith("YT") for e in errors)
    for e in errors:
        print("feed error:", e, file=sys.stderr)
    fresh = []
    for i in sorted(items, key=lambda x: x["t"]):
        if i["link"] and i["link"] not in seen:
            seen[i["link"]] = now; fresh.append(i)
    recent += [i for i in fresh if i["kind"] == "news"]
    for i in fresh:
        if i["kind"] == "news" and i["t"] < now - MAX_AGE_H * 3600:
            continue
        s, why = score(i, recent)
        print(f"{s:>2} [{i['src']}] {i['title']}  ({'; '.join(why)})")
        if s >= FIRE_SCORE:
            pending.append(dict(i, score=s, why=why))
    # re-score pending news: a story can become "big" once a 2nd/3rd outlet picks it up
    for i in recent:
        if i["t"] > now - MAX_AGE_H * 3600 and i["link"] not in {p["link"] for p in pending} and i["link"] not in done:
            s, why = score(i, recent)
            if s >= FIRE_SCORE and s > st.get("scored", {}).get(i["link"], 0):
                pending.append(dict(i, score=s, why=why))
    scored = {i["link"]: score(i, recent)[0] for i in recent}

    et = datetime.now(TZ)
    quiet = QUIET_ET[0] <= et.hour < QUIET_ET[1]
    gap_ok = now - st.get("last_fire", 0) >= MIN_GAP_MIN * 60
    urgent = any(p["score"] >= 7 and p["kind"] == "news" for p in pending)
    fired = False
    day = et.strftime("%Y-%m-%d")
    sent = st.get("trailers_sent", {}).get(day, 0)
    # Trailers past the daily cap are still sent (Roth: every new trailer gets uploaded), but they don't
    # wake Claude on their own: they ride along with the next wake, or go out as a digest after 2 hours.
    for k, p in enumerate([p for p in pending if p["kind"] == "trailer"]):
        if sent + k >= TRAILERS_PER_DAY and "over_cap" not in p:
            p["over_cap"] = now; p["why"] = p["why"] + [f"over today's {TRAILERS_PER_DAY}-trailer cap"]
    normal = [p for p in pending if "over_cap" not in p]
    stale_over = any(now - p["over_cap"] >= 2 * 3600 for p in pending if "over_cap" in p)
    urgent = urgent or (stale_over and not normal)
    if pending and not quiet and ((normal and gap_ok) or urgent):
        pending.sort(key=lambda p: (-p["score"], -p["t"]))
        lines = [f"- [{'TRAILER ' + p['src'] + ' YouTube' if p['kind'] == 'trailer' else p['src']}] {p['title']} | "
                 f"{time.strftime('%H:%MZ', time.gmtime(p['t']))} | score {p['score']} ({'; '.join(p['why'])}) | {p['link']}"
                 for p in pending]
        text = (f"GitHub news watcher, {et.strftime('%Y-%m-%d %H:%M ET')}: {len(pending)} qualifying item(s) since the last wake.\n"
                + "\n".join(lines))
        fired = fire(text, dry)
        if fired:
            st["last_fire"] = now
            st.setdefault("fires", []).append({"t": now, "n": len(pending)})
            done.update({p["link"]: now for p in pending})
            st["trailers_sent"] = {day: sent + sum(1 for p in pending if p["kind"] == "trailer")}
            pending = []
    st.update({"last": now, "yt_last": yt_last if yt_failed else now,
               "seen": {k: v for k, v in seen.items() if v > now - 48 * 3600},
               "recent": recent, "done": {k: v for k, v in done.items() if v > now - 48 * 3600}, "pending": pending, "scored": scored,
               "fires": [f for f in st.get("fires", []) if f["t"] > now - 7 * 86400]})
    json.dump(st, open(path, "w"))
    print(f"{len(fresh)} new items, {len(pending)} pending, fired={fired}, quiet={quiet}, "
          f"wakes in last 24h: {sum(1 for f in st['fires'] if f['t'] > now - 86400)}")


if __name__ == "__main__":
    main()
