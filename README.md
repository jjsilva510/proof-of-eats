# GrubSeal 🍽️

A Nostr-native food check-in & review app — verifiable, censorship-resistant dining history where your reviews are signed by *your* key and live on relays, not in a corporate database. Structured TASTE / ENVIRON / SERVICE scores make them actually useful.

> **Note on the repo name:** `proof-of-eats` is the legacy name. The product is **GrubSeal** ([grubseal.com](https://grubseal.com) pending registration).

## How It Works

- **No login needed**: create a free Nostr keypair in-browser, or connect a NIP-07 signer (Alby / nos2x on desktop & Android browsers; Nostr Build Shack / Nostash on iPhone Safari) — your key never leaves your control. Backup is surfaced the moment the key is created and always available in Settings. An embedded key can be swapped for a live extension via Settings → "Use extension instead".
- **Relay Network**: reviews, profiles, and venues publish to configured Nostr relays (primal, nos.lol, damus, nostr.wine, snort — add/remove in Settings).
- **Open data**: anything you publish is readable by any Nostr client.

## Event Formats (current — homemade, pre-NIP)

Reviewed venues are identified by the address `30023:<author-pubkey>:<venue-id>`.

### Venue registry — kind `30023` (parameterized/replaceable, NIP-33 style)

One event per venue per author; the newest event for the same `d` tag wins (edit = republish).
Discovery queries filter `#t: ["grubseal-venue"]` — a bare kind-30023 query is drowned by the
NIP-23 article firehose within hours. Events published before this tag existed are not discoverable.

```jsonc
{
  "kind": 30023,
  "tags": [
    ["d", "<venue-id>"],          // stable slug: name-<timestamp>
    ["t", "grubseal-venue"],      // narrowing tag for discovery (#t query)
    ["title", "<venue name>"],
    ["t", "<category>"],          // food | cafe | bar | ...
    ["t", "<cuisine>", ...],      // repeated per cuisine
    ["image", "<photo url>"],     // repeated: photo + photos[] gallery (deduped)
    ["video", "<cover video url>", "<poster url>"],
    ["web", "<website>"],
    ["location", "<address, neighborhood, city>"]
  ],
  "content": "<JSON venue record: name, neighborhood, city, location, address, cuisine[], category, priceRange, photo, photos[], description, website, acceptsBtc>"
}
```

### Review — kind `1985`

```jsonc
{
  "kind": 1985,
  "tags": [
    ["a", "30023:<author-pubkey>:<venue-id>"],   // references the venue address
    ["L", "com.proofofeat.taste"],               // score classes declared with uppercase L
    ["l", "8.5", "com.proofofeat.taste"],        // value in lowercase l
    ["l", "7.0", "com.proofofeat.environment"],
    ["l", "8.0", "com.proofofeat.service"],
    ["l", "32",  "com.proofofeat.price"],        // $ per person
    ["image", "<url>", ...],                     // optional photos
    ["video", "<url>", "<poster-url>"],          // optional videos (poster = thumbnail frame)
    ["zap", "<lud16>"]                           // optional, reviewer's LN address
  ],
  "content": "<review text>"
}
```

> These formats are homemade and stable through beta validation; a public NIP will be written only after real users prove the model. (The `com.proofofeat.*` class strings are protocol identifiers baked into published events — renaming them is a format decision, not a copy fix.)

### Review media — NIP-96 uploads (video-first; owner decision 2026-12-05)

Videos and photos attach to reviews and venues. The composer uploads each file to a
**NIP-96 file storage server** (default `https://nostr.build`, configurable in
Settings → Media uploads), authenticated with a short-lived **NIP-98 kind-27235** event
signed by the active identity, then references the returned URL in the event tags above —
media never lives on a GrubSeal server. Photos are downscaled client-side (≤1568px JPEG)
and videos get an auto-captured first-frame poster before upload. nostr.build's free tier
caps files at 20MB; its upload response carries `nip94_event.tags` (`url`/`m`/`thumb`)
while spec-shaped servers answer with `file.url` — the client parses both.

UI: venue cards that have video open a **TikTok-style vertical reels feed** (venue info at
the bottom, swipe ⇅ between venues, sound/venue-page/review rail); venue detail pages get
an **Instagram-style horizontal media carousel** plus a full-screen lightbox (swipe ⇄
between every photo and video). `app/demo-media/` holds small generated demo clips with
DEMO burned into the frame so the experience is explorable before real uploads exist.

### Venue import — kind `30402` (READ-ONLY interop, nothing stored by us)

Other Nostr food apps publish venue listings on the same public relays. At startup the browser
REQs them and merges them into the feed as venues (green `via <App>` chip) — no data is copied
to the GrubSeal server; the source of truth stays on the relays.

Current sources (`VENUE_IMPORT_SOURCES` in `index.html`):
- **Nostr Bites** (`nostr-bites.shakespeare.wtf`, pk `a8d1560d…`): kind `30402`, `["t","nostr-bites"]`,
  `["d",…]` id, `title`/`city`/`address`/`location`/`region`/`category`/`image`/`website`/`summary`/
  `status active`. Imported ids are namespaced `nb-<d-tag>` (NIP-33 newest-wins per author+`d`).
  Each source declares `section: 'food' | 'experience'` — experience imports render in the
  Discover page's **✨ Experiences & more** section instead of the main food grid.
- **Mapping Bitcoin — deferred, not wired**: reviews are kind `38381` (`d`/`i` = `osm:node/…`, `rating` 1–5,
  `g` ladder, `image`), but venue names/cities live only in their no-CORS backend; relay content is
  currently one author's test data. Revisit when they (or another app) publish named venue events
  or an API with CORS.

Guards: provenance `t` tag must match the source, `status` (when present) must be `active`,
`title`+`city` required. To import another app, add one `{tag,label,idPrefix,section}` entry.

## Tech Stack

- Static single-page vanilla HTML/CSS/JS — no build step, no backend
- `nostr-tools` bundle **vendored locally** (`vendor/nostr.bundle.js`) — key generation and signing work even offline; only relay publish/read need network

## Development

```bash
git clone https://github.com/jjsilva510/proof-of-eats.git
cd proof-of-eats
python3 -m http.server 8123   # then open http://localhost:8123
```

## Concurrent editing (multiple agents/sessions)

This clone is shared by more than one agent/session (Hermes + OpenClaw). `index.html` is a
single file, so simultaneous edits clobber each other. Coordinate with the per-file edit lock:

```bash
export GRUBSEAL_HOLDER=<your-session-id>      # once per session
python3 deploy/coord.py acquire index.html    # BEFORE editing
# ... edit, verify, commit, push ...
python3 deploy/coord.py release index.html    # AFTER committing
python3 deploy/coord.py status                # who holds what
```

- The **pre-commit hook** refuses to commit `index.html` unless `GRUBSEAL_HOLDER` matches the
  lock holder — an uncoordinated commit fails with instructions instead of clobbering work.
- Locks expire (TTL 900s default); a stale lock can be taken over. Every acquire / renew /
  release / takeover is audited in `.coord/ledger.log` (gitignored).
- Emergency bypass: `git commit --no-verify` (uncoordinated — use sparingly).
- Before pushing, `git pull --rebase` so concurrent commits serialize cleanly.

## Deploy

> **Dev-first gate (owner, 2026-12-05):** changes go to **dev `localhost:8123`** for Jeffrey's review first. Do **not** deploy to prod (`deploy.sh staging` / scp to `/var/www/grubseal`) until he explicitly approves. Committing to git is not deploying to prod.

`deploy/deploy.sh` — rsyncs the app + NIP-05 `nostr.json` to the VPS and installs the Caddy block (`deploy/Caddyfile.grubseal`). `deploy/deploy.sh --check` verifies live endpoints without changing anything.

## Resources

- [Nostr Protocol](https://nostr.com/) · [NIP-07 (Window Signer)](https://github.com/nostr-protocol/nips/blob/master/07.md) · [NIP-33 (Parameterized Replaceable Events)](https://github.com/nostr-protocol/nips/blob/master/33.md) · [Alby](https://getalby.com/)

## License

MIT — Built with 🤍 on Nostr
