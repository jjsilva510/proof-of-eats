# GrubSeal 🍽️

A Nostr-native food check-in & review app — verifiable, censorship-resistant dining history where your reviews are signed by *your* key and live on relays, not in a corporate database. Structured TASTE / ENVIRON / SERVICE scores make them actually useful.

> **Note on the repo name:** `proof-of-eats` is the legacy name. The product is **GrubSeal** ([grubseal.com](https://grubseal.com) pending registration).

## How It Works

- **No login needed**: create a free Nostr keypair in-browser, or connect a NIP-07 signer (Alby) — your key never leaves your control. Backup is surfaced the moment the key is created and always available in Settings.
- **Relay Network**: reviews, profiles, and venues publish to configured Nostr relays (primal, nos.lol, damus, nostr.wine, snort — add/remove in Settings).
- **Open data**: anything you publish is readable by any Nostr client.

## Event Formats (current — homemade, pre-NIP)

Reviewed venues are identified by the address `30023:<author-pubkey>:<venue-id>`.

### Venue registry — kind `30023` (parameterized/replaceable, NIP-33 style)

One event per venue per author; the newest event for the same `d` tag wins (edit = republish).

```jsonc
{
  "kind": 30023,
  "tags": [
    ["d", "<venue-id>"],          // stable slug: name-<timestamp>
    ["title", "<venue name>"],
    ["t", "<category>"],          // food | cafe | bar | ...
    ["t", "<cuisine>", ...],      // repeated per cuisine
    ["image", "<photo url>"],
    ["web", "<website>"],
    ["location", "<address, neighborhood, city>"]
  ],
  "content": "<JSON venue record: name, neighborhood, city, location, address, cuisine[], category, priceRange, photo, description, website, acceptsBtc>"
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
    ["image", "<url>", ...],                     // optional
    ["zap", "<lud16>"]                           // optional, reviewer's LN address
  ],
  "content": "<review text>"
}
```

> These formats are homemade and stable through beta validation; a public NIP will be written only after real users prove the model. (The `com.proofofeat.*` class strings are protocol identifiers baked into published events — renaming them is a format decision, not a copy fix.)

## Tech Stack

- Static single-page vanilla HTML/CSS/JS — no build step, no backend
- `nostr-tools` bundle **vendored locally** (`vendor/nostr.bundle.js`) — key generation and signing work even offline; only relay publish/read need network

## Development

```bash
git clone https://github.com/jjsilva510/proof-of-eats.git
cd proof-of-eats
python3 -m http.server 8123   # then open http://localhost:8123
```

## Deploy

`deploy/deploy.sh` — rsyncs the app + NIP-05 `nostr.json` to the VPS and installs the Caddy block (`deploy/Caddyfile.grubseal`). `deploy/deploy.sh --check` verifies live endpoints without changing anything.

## Resources

- [Nostr Protocol](https://nostr.com/) · [NIP-07 (Window Signer)](https://github.com/nostr-protocol/nips/blob/master/07.md) · [NIP-33 (Parameterized Replaceable Events)](https://github.com/nostr-protocol/nips/blob/master/33.md) · [Alby](https://getalby.com/)

## License

MIT — Built with 🤍 on Nostr
