#!/usr/bin/env node
// GrubSeal venue seeder (plan 1.2).
// Builds kind-30023 registry events in the EXACT shape the app publishes
// (venueEventTemplate in index.html) and either shows them (default: DRY RUN)
// or publishes them to relays (--publish).
//
// Key handling — non-negotiable:
//   * The signing key comes ONLY from env GRUBSEAL_NSEC (nsec1… or 64-hex),
//     supplied at run time by the identity owner. Never stored in a file,
//     never logged. For self-tests use --testkey (throwaway key, events
//     MUST carry a TEST/ignore label in their description).
//   * Publishing under the main identity requires the owner's explicit go-ahead.
//
// Usage:
//   node deploy/seed.js deploy/venues.json                  # dry run (no key needed)
//   node deploy/seed.js deploy/venues.json --publish        # sign + publish (needs GRUBSEAL_NSEC)
//   node deploy/seed.js deploy/venues.json --publish --testkey   # verify tool w/ throwaway key
//   node deploy/seed.js --verify <pubkeyHex>                # list venues an author has published
//
// Idempotency: d-tag = v.id || slug(name)[+slug(neighborhood) on collision].
// NIP-33 replaceable events => re-runs REPLACE (newest wins), never duplicate.
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');

vm.runInThisContext(fs.readFileSync(path.join(__dirname, '..', 'vendor', 'nostr.bundle.js'), 'utf8'));
const NT = globalThis.NostrTools;

const RELAYS = [
  'wss://relay.primal.net',
  'wss://nos.lol',
  'wss://relay.snort.social',
  'wss://relay.damus.io',
];
const VENUE_KIND = 30023;

const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

// Mirror of app venueEventTemplate — keep in sync if the format changes.
function venueEvent(v, createdAt) {
  const tags = [['d', v.id], ['t', 'grubseal-venue'], ['title', v.name], ['t', v.category || 'food']];
  (v.cuisine || []).forEach((c) => tags.push(['t', c]));
  if (v.photo) tags.push(['image', v.photo]);
  if (v.website && v.website !== '#') tags.push(['web', v.website]);
  const loc = [v.address, v.neighborhood, v.city].filter(Boolean).join(', ');
  if (loc) tags.push(['location', loc]);
  const record = {
    name: v.name, neighborhood: v.neighborhood || '', city: v.city || '',
    location: v.location || '', address: v.address || '',
    cuisine: v.cuisine || [], category: v.category || 'food',
    priceRange: v.priceRange || '$$', photo: v.photo || '',
    description: v.description || '', website: v.website || '#',
    acceptsBtc: !!v.acceptsBtc,
  };
  return { kind: VENUE_KIND, created_at: createdAt || Math.floor(Date.now() / 1000), tags, content: JSON.stringify(record) };
}

function assignStableIds(list) {
  const base = list.map((v) => v.id || slug(v.name));
  const freq = base.reduce((m, b) => (m[b] = (m[b] || 0) + 1, m), {});
  list.forEach((v, i) => {
    if (v.id) return;
    v.id = freq[base[i]] > 1 ? base[i] + '-' + (slug(v.neighborhood) || String(i)) : base[i];
  });
  return list;
}

function validate(list) {
  const errs = [];
  list.forEach((v, i) => {
    if (!v.name || !v.neighborhood || !v.city || !(v.cuisine || []).length) {
      errs.push(`venue[${i}] "${v.name || '?'}": missing required name/neighborhood/city/cuisine`);
    }
  });
  return errs;
}

// --- relay I/O (same raw-WebSocket pattern as the app) ---
function publishEvent(signed) {
  return Promise.all(RELAYS.map((relay) => new Promise((resolve) => {
    let ws, done = false;
    const finish = (ok, note) => { if (!done) { done = true; try { ws && ws.close(); } catch (e) {} resolve({ relay, ok, note }); } };
    try { ws = new WebSocket(relay); } catch (e) { return finish(false, e.message); }
    const t = setTimeout(() => finish(false, 'timeout'), 8000);
    ws.onopen = () => { try { ws.send(JSON.stringify(['EVENT', signed])); } catch (e) { finish(false, e.message); } };
    ws.onmessage = (m) => { try { const x = JSON.parse(m.data); if (x[0] === 'OK' && x[1] === signed.id) { clearTimeout(t); finish(x[2] === true, x[3] || ''); } } catch (e) {} };
    ws.onerror = () => { clearTimeout(t); finish(false, 'ws-error'); };
  })));
}

function verifyAuthor(pkHex) {
  return Promise.all(RELAYS.map((relay) => new Promise((resolve) => {
    const out = []; let ws, done = false;
    const finish = () => { if (!done) { done = true; try { ws && ws.close(); } catch (e) {} resolve({ relay, venues: out }); } };
    try { ws = new WebSocket(relay); } catch (e) { return finish(); }
    const t = setTimeout(finish, 8000);
    ws.onopen = () => ws.send(JSON.stringify(['REQ', 'seed-check', { kinds: [VENUE_KIND], authors: [pkHex], limit: 200 }]));
    ws.onmessage = (m) => { try { const x = JSON.parse(m.data);
      if (x[0] === 'EVENT') out.push({ d: (x[2].tags.find((q) => q[0] === 'd') || [])[1], title: (x[2].tags.find((q) => q[0] === 'title') || [])[1] });
      else if (x[0] === 'EOSE') { clearTimeout(t); finish(); }
    } catch (e) {} };
    ws.onerror = () => { clearTimeout(t); finish(); };
  })));
}

// --- main ---
(async () => {
  const args = process.argv.slice(2);
  const flags = new Set(args.filter((a) => a.startsWith('--')));

  if (flags.has('--verify')) {
    const pk = args[args.indexOf('--verify') + 1];
    if (!pk || !/^[0-9a-f]{64}$/.test(pk)) { console.error('usage: seed.js --verify <64-hex-pubkey>'); process.exit(2); }
    const results = await verifyAuthor(pk);
    results.forEach((r) => { console.log(`${r.relay}: ${r.venues.length} venue(s)`); r.venues.forEach((v) => console.log(`   d=${v.d}  "${v.title}"`)); });
    return;
  }

  const file = args.find((a) => !a.startsWith('--'));
  if (!file) { console.error('usage: seed.js <venues.json> [--publish] [--testkey] | --verify <pubkeyHex>'); process.exit(2); }
  let list = JSON.parse(fs.readFileSync(file, 'utf8')).filter((v) => v && typeof v === 'object');
  list.forEach((v) => delete v._comment);
  list = list.filter((v) => Object.keys(v).length);
  list = assignStableIds(list);
  const errs = validate(list);
  if (errs.length) { errs.forEach((e) => console.error('!! ' + e)); process.exit(2); }
  const ids = list.map((v) => v.id);
  const dupes = ids.filter((x, i) => ids.indexOf(x) !== i);
  if (dupes.length) { console.error('!! duplicate ids after slug: ' + dupes.join(', ') + ' — set explicit "id" on the colliding entries'); process.exit(2); }

  const publish = flags.has('--publish');
  let sk = null, label = 'ENV KEY';
  if (flags.has('--testkey')) {
    sk = NT.generateSecretKey();
    label = 'THROWAWAY TESTKEY';
    if (!list.every((v) => /test|ignore/i.test(v.description || ''))) { console.error('!! --testkey requires every description to contain TEST/ignore (relays are append-only)'); process.exit(2); }
  } else if (publish) {
    const raw = process.env.GRUBSEAL_NSEC;
    if (!raw) { console.error('!! publishing needs GRUBSEAL_NSEC (nsec1… or 64-hex) supplied at run time, or --testkey for tool self-test'); process.exit(2); }
    sk = /^[0-9a-f]{64}$/.test(raw) ? Uint8Array.from(Buffer.from(raw, 'hex')) : NT.nip19.decode(raw).data;
  }

  console.log(`mode: ${publish ? 'PUBLISH' : 'DRY RUN'}   key: ${publish ? label : '(unsigned)'}   venues: ${list.length}`);
  const pkHex = sk ? NT.getPublicKey(sk) : null;

  for (let i = 0; i < list.length; i++) {
    const tmpl = venueEvent(list[i]);
    if (!publish) {
      console.log(`\n[${i + 1}/${list.length}] ${list[i].name}\n  d=${tmpl.tags[0][1]}\n  title=${(tmpl.tags.find((t) => t[0] === 'title') || [,''])[1]}  loc=${(tmpl.tags.find((t) => t[0] === 'location') || [,''])[1]}`);
      console.log('  content=' + tmpl.content);
      continue;
    }
    const signed = NT.finalizeEvent(tmpl, sk);
    const res = await publishEvent(signed);
    const okc = res.filter((r) => r.ok).length;
    console.log(`[${i + 1}/${list.length}] ${list[i].name} -> ${okc}/${RELAYS.length} relays  id=${signed.id.slice(0, 12)}…  ${res.map((r) => (r.ok ? '+' : '-') + r.relay.split('//')[1].split('.')[0]).join(' ')}`);
  }
  if (publish) console.log(`\ndone. author pubkey: ${pkHex}\nverify later with: node deploy/seed.js --verify ${pkHex}`);
})().catch((e) => { console.error('FATAL: ' + e.message); process.exit(1); });
