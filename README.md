# Brianna's Reading Room

A public, static reading room. It gathers recent videos and essays from a hand-maintained list of YouTube channels and Substacks, and links out to a few social profiles. The page is dark academia: walnut and oxblood, parchment text, antique gold, Cormorant Garamond for display and EB Garamond for body.

There is no server. `build.py` fetches the feeds and writes plain HTML, CSS, and JavaScript into `site/`. The browser never requests a feed. YouTube plays in place only after a click, from a `youtube-nocookie.com` embed. X and Instagram are link cards. Nothing is fetched from those networks.

## Add or remove a source

Edit `sources.json`, then run the build. The next scheduled run picks up the same file.

**YouTube.** Add an entry and resolve the channel id once:

```json
{
  "type": "youtube",
  "handle": "example",
  "channel_id": null,
  "title": null,
  "feed_url": null,
  "status": "unresolved"
}
```

Open `https://www.youtube.com/@example` and take the channel id from `<link rel="canonical" href=".../channel/UC...">` (or from `"externalId"`). Then set `title` from the channel name, `feed_url` to `https://www.youtube.com/feeds/videos.xml?channel_id=UC...`, and `status` to `"resolved"`. If the handle 404s, leave `status` as `"unresolved"` and add a `note`. Unresolved entries stay in the footer and are not fetched.

`@danielvitalishow` is unresolved on purpose. That URL 404s. `@danielvitali` exists but is not confirmed to be the same channel, so it is not used.

**Substack.** Add the publication’s real feed. The build follows redirects, including custom domains:

```json
{
  "type": "substack",
  "name": "example",
  "title": "Example",
  "feed_url": "https://example.substack.com/feed",
  "status": "resolved"
}
```

Confirm the URL returns RSS (an `<rss>` document, usually `application/xml`) before marking it resolved. If you cannot find the publication with confidence, set `status` to `"unresolved"`, leave `feed_url` null, and explain that in `note`.

**Socials.** These are links only. They are not fetched.

```json
{
  "type": "social",
  "platform": "x",
  "handle": "Example",
  "title": "Example Name",
  "profile_url": "https://x.com/Example",
  "status": "link_only",
  "blurb": "Posts stay on X, so this card links to the profile instead."
}
```

Use `"platform": "instagram"` and an Instagram profile URL for an Instagram card. Removing a source is deleting its entry. It drops out of `cache.json` on the next build.

Each resolved feed keeps at most 5 items from the last 14 days. If a fetch fails, the previous good items stay and the footer says so.

## Run it locally

Python 3.9 or newer. The standard library is enough (no pip install).

```bash
python3 build.py
python3 -m http.server -d site 8000
```

Then open `http://127.0.0.1:8000`.

`python3 build.py --skip-fetch` re-renders `site/` from the `cache.json` already on disk. `--days 14` and `--max 5` change the window and the per-source cap.

`cache.json` is the gathered data. `site/` is generated and is not committed. GitHub Actions builds it on every deploy.

## GitHub Pages

The site is meant to be served by GitHub Pages from a GitHub repository. One-time setup:

1. Push this repository to GitHub.
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
3. **Settings → Actions → General → Workflow permissions → Read and write permissions.** The refresh commits `cache.json` back to `main`, which needs write access. That commit is what keeps the repository active, so GitHub does not disable the daily schedule after 60 days without activity.

`.github/workflows/pages.yml` runs on a push to `main`, from **Actions → Refresh and deploy → Run workflow**, and every day at 13:00 UTC (6:00 AM Mountain Standard Time; 7:00 AM during daylight time). It builds the site, commits `cache.json` when the file changed, and deploys `site/` with `actions/configure-pages`, `actions/upload-pages-artifact`, and `actions/deploy-pages`. The data commit message includes `[skip ci]` so that push does not start another run. The same run still deploys the site it just built.
