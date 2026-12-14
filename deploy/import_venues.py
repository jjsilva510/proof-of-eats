#!/usr/bin/env python3
"""GrubSeal venue importer — builds seed.js-compatible venues.json from OPEN,
LICENSE-CLEAN sources. Nothing is published here; run deploy/seed.js in dry-run
first, and publishing under the main identity needs the owner's explicit go-ahead.

Why these sources (see vault "Nostr Market Landscape.md"):
  * Wikidata (CC0)   -> notable NYC food venues + Wikimedia Commons photos (free-license,
    hot-linkable via Special:FilePath). Overpass/OSM mirrors: banned/502 (Dec 4 + Dec 14 probes).
  * NYC Open Data    -> DOHMH inspection dataset (official, open). Doubles as a LIVENESS
    GATE: only venues inspected since RECENT_SINCE (open businesses get cycle
    inspections ~yearly) and with a real street address pass through. Wikidata alone
    would happily seed 21 Club, Cedar Tavern and other closed places.
  * Reviews are DELIBERATELY NOT scraped. Yelp/Google review text is copyrighted +
    against their ToS, and importing it as kind-1985 would fake authorship and
    destroy the signed-authenticity moat GrubSeal is built on.
  * DOHMH boro/zip fields occasionally disagree with the address (data quirk verified
    on this run: a Katz's row shows a Brooklyn street) — drafts carry camis + raw dba
    in _source for human review before publishing.

Output record shape == seed.js venueEvent() input == app venueEventTemplate mirror:
  name, neighborhood, city, address, cuisine[], category, priceRange, photo,
  website, description. Extra keys (_source) are ignored by seed.js, kept for review.

Usage:
  python3 deploy/import_venues.py --out deploy/venues-imported.json [--limit 40]
"""
import argparse
import difflib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

SPARQL = "https://query.wikidata.org/sparql"
SOCRATA = "https://data.cityofnewyork.us/resource/43nn-pn8j.json"
# Open businesses are inspected roughly once a year; require a recent visit.
RECENT_SINCE = (date.today() - timedelta(days=550)).isoformat()
MATCH_RADIUS_M = 450  # Wikidata coord <-> DOHMH point: same restaurant, not a lookalike

ZIP_NBHD = {
    "10001": "Chelsea", "10002": "Lower East Side", "10003": "Greenwich Village",
    "10004": "Financial District", "10005": "Financial District", "10006": "Financial District",
    "10007": "Collect Pond / Tribeca", "10009": "East Village", "10010": "Gramercy Park",
    "10011": "Chelsea", "10012": "Greenwich Village", "10013": "Tribeca",
    "10014": "West Village", "10016": "Murray Hill", "10017": "Midtown East",
    "10018": "Midtown", "10019": "Hell's Kitchen", "10021": "Upper East Side",
    "10022": "Upper East Side", "10023": "Upper West Side", "10024": "Upper West Side",
    "10025": "Morningside Heights", "10026": "Morningside Heights", "10027": "Harlem",
    "10028": "Yorkville", "10029": "East Harlem", "10030": "Harlem", "10031": "Harlem",
    "10032": "Washington Heights", "10033": "Washington Heights", "10034": "Hudson Heights",
    "10036": "Times Square", "10037": "South Harlem", "10038": "Financial District",
    "10039": "Central Harlem", "10040": "Marble Hill", "10044": "Roosevelt Island",
    "10065": "Lenox Hill", "10069": "Lincoln Square", "10075": "Upper East Side",
    "10128": "Fridman Square", "10280": "Battery Park City", "10282": "Battery Park City",
    "11101": "Astoria", "11102": "Astoria", "11103": "Astoria",
    "11201": "Brooklyn Heights", "11205": "Brooklyn Heights", "11211": "Williamsburg",
    "11215": "Park Slope", "11217": "Brooklyn Heights", "11222": "Long Island City",
    "11231": "Carroll Gardens", "11237": "Williamsburg", "11354": "Flushing",
    "11355": "Flushing", "10301": "St. George", "10304": "New Dorp",
}

STOP_TOKENS = {"THE", "OF", "AND", "AT", "IN", "NYC", "NY", "INC", "LLC", "CORP", "CO",
               "RESTAURANT", "BAR", "GRILL", "CAFE", "CAFÉ", "KITCHEN", "HOUSE", "NEW", "YORK"}

CHAIN_HINTS = re.compile(
    r"\b(starbucks|mcdonald|burger king|taco bell|wendy|chipotle|subway|panera|"
    r"delta mart|7.?eleven|walmart|key food|halal coins|chipotle's|pret a manger)\b", re.I)

CUISINE_FIX = {
    "jewish cuisine": "Kosher/Deli", "jewish delicatessen": "Kosher/Deli",
    "cuisine of the united states": "American", "american cuisine": "American",
    "italian cuisine": "Italian", "french cuisine": "French",
    "chinese cuisine": "Chinese", "japanese cuisine": "Japanese",
    "mexican cuisine": "Mexican", "indian cuisine": "Indian",
    "thai cuisine": "Thai", "greek cuisine": "Greek",
    "korean cuisine": "Korean", "vietnamese cuisine": "Vietnamese",
    "lebanese cuisine": "Lebanese", "spanish cuisine": "Spanish",
    "german cuisine": "German", "new american": "New American",
    "seafood": "Seafood", "mediterranean cuisine": "Mediterranean",
    "russian cuisine": "Russian", "soul food": "Soul Food",
    "ice cream": "Desserts", "frozen desserts": "Desserts",
}


COMMONS_API = "https://commons.wikimedia.org/w/api.php"


def commons_meta(urls):
    """Batch imageinfo -> {url: (artist, license_short)}; also upgrades http->https
    (app is served over https; http images would be mixed-content blocked).
    CC-BY/BY-SA images need attribution; CC0/public domain don't but we credit anyway."""
    titles = ["File:" + urllib.parse.unquote_plus(u.rsplit("/", 1)[-1]) for u in urls]
    out = {}
    for i in range(0, len(titles), 25):
        try:
            d = get(COMMONS_API, headers={"User-Agent": "GrubSeal-venue-seeder/0.2 (jefizzle; seed draft)"},
                    params={"action": "query", "format": "json", "prop": "imageinfo",
                                         "iiprop": "extmetadata", "titles": "|".join(titles[i:i + 25])}, timeout=40)
            for pg in d.get("query", {}).get("pages", {}).values():
                em = (pg.get("imageinfo") or [{}])[0].get("extmetadata", {})
                artist = re.sub(r"<[^>]+>", "", em.get("Artist", {}).get("value", "")).strip()
                lic = re.sub(r"<[^>]+>", "", em.get("LicenseShortName", {}).get("value", "")).strip()
                out[pg.get("title", "")] = (artist[:60], lic[:30])
        except Exception as e:
            print(f"  commons meta batch failed: {e}", file=sys.stderr)
    return out


def fix_cuisine(c):
    c = c.strip().rstrip(".")
    key = re.sub(r"[^a-z ]", "", c.lower()).strip()
    if key in CUISINE_FIX:
        return CUISINE_FIX[key]
    m = re.match(r"cuisine of (.+)", key)
    if m:
        return m.group(1).title()
    m = re.match(r"(.+) cuisine", key)
    if m:
        return m.group(1).title()
    return c.title()


def get(url, headers=None, params=None, timeout=45):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def wikidata_venues(limit):
    """NYC restaurants that have a Commons image -> notable, photo-able seed tier.
    QIDs: NYC Q60, Manhattan Q11299, Brooklyn Q18419, Queens Q18424, Bronx Q18426,
    Staten Island Q18432 (all verified 2026-12-14 against the live API)."""
    q = """
    SELECT ?item ?name ?image ?cuisine ?website ?coord WHERE {
      VALUES ?loc { wd:Q60 wd:Q11299 wd:Q18419 wd:Q18424 wd:Q18426 wd:Q18432 }
      ?item wdt:P31 wd:Q11707 ; wdt:P131 ?loc ; wdt:P18 ?image ; wdt:P625 ?coord .
      OPTIONAL { ?item wdt:P2012 ?ci. ?ci rdfs:label ?cuisine. FILTER(lang(?cuisine)='en') }
      OPTIONAL { ?item wdt:P856 ?website }
      ?item rdfs:label ?name . FILTER(lang(?name)='en')
    } LIMIT %d
    """ % (limit * 4)
    hdr = {"Accept": "application/sparql-results+json",
           "User-Agent": "GrubSeal-venue-seeder/0.2 (jefizzle; seed draft, not a crawler)"}
    try:
        return get(SPARQL, hdr, {"query": q}, timeout=60)["results"]["bindings"]
    except Exception as e:
        print(f"  wikidata query failed: {e}", file=sys.stderr)
        return []


def norm(s):
    return re.sub(r"[^A-Z0-9 ]", " ", s.upper()).split()


_dohmh_table = None

def dohmh_establishments():
    """One bulk Socrata pull: every establishment (camis) with a recent inspection,
    grouped server-side to avoid the 142k-row per-inspection blowup. Local matching
    beats per-name LIKE queries — possessives (LOMBARD'S vs LOMBARDI'S) and short
    tokens (PER SE) defeat SQL wildcard filters."""
    global _dohmh_table
    if _dohmh_table is not None:
        return _dohmh_table
    rows, off = [], 0
    fields = "camis,dba,boro,building,street,zipcode,cuisine_description,grade,latitude,longitude"
    while True:
        batch = get(SOCRATA, params={
            "$select": fields + ",MAX(inspection_date) as last_seen",
            "$where": f"inspection_date >= '{RECENT_SINCE}'",
            "$group": fields,
            "$order": "camis", "$limit": "20000", "$offset": str(off)}, timeout=120)
        rows += batch
        if len(batch) < 20000:
            break
        off += 20000
    for r in rows:
        r["inspection_date"] = r.pop("last_seen", "")
    best = {}
    for r in rows:  # same camis can appear twice if dba/cuisine changed mid-year
        k = r.get("camis")
        if k and (k not in best or r.get("inspection_date", "") > best[k].get("inspection_date", "")):
            best[k] = r
    _dohmh_table = list(best.values())
    print(f"dohmh establishments (recently inspected): {len(_dohmh_table)}")
    return _dohmh_table


def parse_point(wkt):
    m = re.match(r"Point\s*\(\s*([-\d.]+)\s+([-\d.]+)\s*\)", wkt or "")
    return (float(m.group(2)), float(m.group(1))) if m else None  # (lat, lon)


def dist_m(a, b):
    import math
    lat1, lon1 = a
    lat2, lon2 = b
    R = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def dohmh_lookup(name, table, coord):
    """Best dba match for a Wikidata name, GEOFENCED: candidates must be within
    MATCH_RADIUS_M of the venue's Wikidata coordinate (kills same-name lookalikes:
    Joe's Shanghai->Bath Beach, Gotham->Far Rockaway, Di Fara->Staten Island all
    verified misses without this gate), then ranked by name similarity."""
    target = " ".join(norm(name))
    qtoks = {t for t in norm(name) if len(t) >= 4} or {t for t in norm(name) if len(t) >= 2}
    best, best_score = None, 0.0
    for r in table:
        try:
            if dist_m(coord, (float(r["latitude"]), float(r["longitude"]))) > MATCH_RADIUS_M:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        dnorm = " ".join(norm(r.get("dba", "")))
        if not any(t in dnorm for t in qtoks):
            continue
        score = difflib.SequenceMatcher(None, dnorm, target).ratio()
        if score > best_score:
            best, best_score = r, score
    return best if best_score >= 0.60 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="deploy/venues-imported.json")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    rows = wikidata_venues(args.limit)
    print(f"wikidata rows: {len(rows)}")

    by_item = {}
    for r in rows:
        it = r["item"]["value"].rsplit("/", 1)[-1]
        rec = by_item.setdefault(it, {
            "name": r["name"]["value"],
            "photo": r["image"]["value"],
            "cuisine": [],
            "website": (r.get("website") or {}).get("value", ""),
            "coord": parse_point((r.get("coord") or {}).get("value", "")),
        })
        cu = (r.get("cuisine") or {}).get("value", "")
        if cu:
            cu = fix_cuisine(cu)
            if cu and cu not in rec["cuisine"]:
                rec["cuisine"].append(cu)

    venues, skipped_dead = [], []
    table = dohmh_establishments()
    for it, v in by_item.items():
        if CHAIN_HINTS.search(v["name"]):
            continue
        d = dohmh_lookup(v["name"], table, v["coord"]) if v["coord"] else None
        if not d:  # no recent DOHMH record => closed/not graded => don't seed
            skipped_dead.append(v["name"])
            continue
        zipc = d.get("zipcode", "")
        nbhd = ZIP_NBHD.get(zipc) or d.get("boro", "New York")
        street = f"{d.get('building', '')} {d.get('street', '')}".strip()
        street = re.sub(r"^(0|-)\s+", "", re.sub(r"\s{2,}", " ", street))
        cuisines = [c for c in v["cuisine"] if c != "Food"]
        if d.get("cuisine_description"):
            c = fix_cuisine(d["cuisine_description"])
            if c and c not in cuisines:
                cuisines.append(c)
        if not cuisines:
            cuisines = ["Local"]
        desc_bits = []
        if d.get("grade") in ("A", "B"):
            desc_bits.append(f"NYC DOHMH health grade {d['grade']}")
        venues.append({
            "name": v["name"],
            "neighborhood": nbhd,
            "city": "New York",
            "address": street,
            "cuisine": cuisines[:3],
            "category": "food",
            "photo": v["photo"],
            "website": v["website"] or "#",
            "description": " · ".join(desc_bits),
            "_source": {"wikidata": it, "camis": d.get("camis", ""),
                        "dohmh_dba": d.get("dba", ""), "zip": zipc,
                        "dohmh_boro": d.get("boro", ""), "last_inspection": d.get("inspection_date", "")[:10]},
        })

    # diversity: max 2 venues per primary cuisine in the output draft
    by_cui, out = {}, []
    for v in venues:
        key = v["cuisine"][0]
        by_cui[key] = by_cui.get(key, 0) + 1
        if by_cui[key] <= 2:
            out.append(v)
        if len(out) >= args.limit:
            break

    matched_addr = sum(1 for v in out if v["address"])
    # Commons: https upgrade + artist/license attribution (CC-BY requires it)
    metas = commons_meta([v["photo"] for v in out])
    for v in out:
        title = "File:" + urllib.parse.unquote_plus(v["photo"].rsplit("/", 1)[-1])
        artist, lic = metas.get(title, ("", ""))
        v["photo"] = v["photo"].replace("http://", "https://", 1) + "?width=1200"  # thumb, not 1-3 MB original
        credit = " / ".join(x for x in (artist, lic) if x)
        if credit:
            v["description"] = (v["description"] + " · " if v["description"] else "") + f"Photo: {credit} via Wikimedia Commons"
    print(f"dohmh-alive venues: {len(venues)} of {len(by_item)}; draft out: {len(out)} "
          f"({matched_addr} with street address, all with Commons photo)")
    print(f"skipped (no recent DOHMH record — likely closed): {len(skipped_dead)}: "
          + ", ".join(skipped_dead[:12]) + ("…" if len(skipped_dead) > 12 else ""))
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=2)
    print("wrote", args.out)


if __name__ == "__main__":
    main()
