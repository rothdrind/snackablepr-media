# snackablepr.com

Static site, no framework. `python3 site/build.py` writes `site/_out/`.
The GitHub Action `.github/workflows/site.yml` (every 10 min) collects `site/content/` from **every branch**,
builds, and pushes the result to branch `site-live`, which Cloudflare Pages serves at snackablepr.com.

## Adding a deep dive (posting pipeline)
After a post goes out, write a spec JSON and run:

    python3 -I site/tools/add_article.py spec.json        # commits + pushes to the current branch
    python3 -I site/tools/add_article.py --patch <slug> --social youtube=https://...   # add links later

The /links page (link in bio) lists the newest 12 articles automatically. Live within ~15 min.

## Spec
title (wrap 1-2 words in *stars* for the yellow accent; 3-8 words), dek (one sentence), category
(Film, TV, Gaming, Box Office, Streaming, Awards, Music), body, take (optional), sources [{name,url}],
social {instagram,tiktok,x,youtube}, image_src (clean photo, no baked-in text, >=1600px wide),
image_alt, image_credit ("Image: Studio"), focus_y (0..1), slug and date optional.

Body markdown-lite: blank-line paragraphs, `## Heading`, `> quote`, `- list`, `1. list`,
`!stat VALUE | label` (consecutive lines make a stat row), `**bold**`, `*italic*`, `[text](url)`.

## SEO + AEO fields (fill on every article)
- `seo_title` (50-65 chars): the searchable headline with full names, e.g. "South Park Drops 'South America' Name for Season 30, Returning in 2027".
  `title` stays the punchy on-page headline. Put the main entity first.
- `tags`: 2-6 entities exactly as people search them ("Avengers: Doomsday", "Marvel Studios", "Robert Downey Jr.", "GTA 6").
  Reuse existing tag spellings (see site/content/articles/*.json) so topic pages grow. Each tag gets a /topics/ page.
- `key_points`: 3 bullet facts, each one complete sentence answering who/what/when. Answer engines quote these.
- `faq`: 2-4 questions people actually ask ("When does X come out?", "Where to stream X?", "Who plays X?") with
  1-2 sentence factual answers. Builds FAQPage schema.
- First paragraph answers the headline directly. Use the full title of every movie/show/game at least once.
- Link to our own earlier stories on the same topic with [text](/news/<slug>/) when relevant.

## Trailer drops
Every official trailer we post also gets a page: category "Trailers", `trailer` = the studio's official YouTube URL.
The page embeds YouTube's own player (click to play, youtube-nocookie); we never host trailer video files.
120-400 words: what the trailer shows, release date, cast, what fans are spotting. image_src optional.

## Writing rules
- 250-700 words. Go deeper than the post: context, numbers, history, what happens next.
- Every fact from a tier-1 source, linked in `sources`. Quote exactly; never invent figures or quotes.
- Original wording, never paste paragraphs from the source. Opinion goes only in `take`.
- Same guardrails as social: deaths, legal allegations and rumors wait for Roth's OK.

## Guides (evergreen hub pages)

A guide turns a topic page (/topics/<slug>/) into an "everything to know" page: key facts, a short explainer, FAQ, sources, then every story with that tag. File: `site/content/hubs/<slug>.json`.

```json
{"tag": "Avengers: Doomsday", "updated": "2026-12-16T19:30:00Z", "image_from": "<article slug for the hero>",
 "title": "*Avengers: Doomsday*: everything to know", "seo_title": "Avengers: Doomsday: Release Date, Cast, Reviews, Box Office",
 "dek": "...", "facts": [["Release date", "Dec. 18, 2026"], ["Director", "..."]], "body": "markdown", "faq": [{"q": "...", "a": "..."}], "sources": [{"name": "...", "url": "..."}]}
```

- `tag` must match the article tag spelling exactly. Articles with that tag link to the guide automatically.
- Update a guide (facts, body, `updated`) when big news lands: reviews, box office, release date moves, awards. The newest `updated` wins across branches.
- Facts only from tier-1 sources, same rules as articles.

Guide trailer + hero (optional hub keys): "image" (file in content/img), "image_alt", "image_credit", "trailer" (official YouTube URL from the studio's own channel), "trailer_title", "trailer_date" (YYYY-MM-DD, enables VideoObject schema). The trailer is embedded click-to-play (youtube-nocookie), never downloaded. When a newer official trailer drops, update these three keys.

## Our own trailer uploads (yt-swaps)
When a trailer is uploaded to our YouTube channel, add `site/content/yt-swaps/<our-video-id>.json` on any branch:
`{"studio": "<studio YouTube URL used in article/hub 'trailer'>", "ours": "<our YouTube URL>", "title": "...", "added": "<UTC ISO>"}`.
Every page whose `trailer` is that studio video then embeds our upload instead (trailer pages, guides, Trailers tab). No other edits needed.
If YouTube blocks or removes our upload, add `"blocked": true` to that file and the site goes back to the studio embed.

Rule (Roth 2026-12-18): every trailer embedded on the site must be OUR channel's upload (custom thumbnail, 16:9). Keep "trailer" = studio URL and add the yt-swaps file right after uploading. The build prints "TODO upload to our channel: ..." for every trailer still playing from a studio channel; work that list down to zero.
