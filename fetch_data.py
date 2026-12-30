"""Download Bundesliga match results (OpenLigaDB) and coach changes (Wikipedia)
and save them as tidy CSV files in data/.

Standard library only. The CSVs are committed, so analysis.py works offline.
"""
import csv
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

SEASONS = range(2009, 2026)  # 2009 means the 2009/10 season
DATA = Path(__file__).parent / "data"
CACHE = Path(__file__).parent / ".cache"

# Wikipedia club names -> OpenLigaDB club names, matched on a distinctive word.
CLUB_KEYS = {
    "heidenheim": "1. FC Heidenheim 1846", "kaiserslautern": "1. FC Kaiserslautern",
    "köln": "1. FC Köln", "nürnberg": "1. FC Nürnberg", "union berlin": "1. FC Union Berlin",
    "mainz": "1. FSV Mainz 05", "leverkusen": "Bayer 04 Leverkusen",
    "dortmund": "Borussia Dortmund", "mönchengladbach": "Borussia Mönchengladbach",
    "bielefeld": "DSC Arminia Bielefeld", "braunschweig": "Eintracht Braunschweig",
    "frankfurt": "Eintracht Frankfurt", "augsburg": "FC Augsburg",
    "bayern munich": "FC Bayern München", "ingolstadt": "FC Ingolstadt 04",
    "schalke": "FC Schalke 04", "pauli": "FC St. Pauli", "düsseldorf": "Fortuna Düsseldorf",
    "hamburg": "Hamburger SV", "hannover": "Hannover 96", "hertha": "Hertha BSC",
    "kiel": "Holstein Kiel", "leipzig": "RB Leipzig", "freiburg": "SC Freiburg",
    "paderborn": "SC Paderborn 07", "darmstadt": "SV Darmstadt 98",
    "bremen": "SV Werder Bremen", "fürth": "SpVgg Greuther Fürth",
    "hoffenheim": "TSG Hoffenheim", "stuttgart": "VfB Stuttgart", "bochum": "VfL Bochum",
    "wolfsburg": "VfL Wolfsburg",
}


def club_name(text):
    low = text.lower()
    return next((name for key, name in CLUB_KEYS.items() if key in low), "")


def get_json(url, tries=3):
    """GET with a short timeout, a few retries, and an on-disk cache."""
    cached = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": "bundesliga-study/1.0"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read().decode("utf-8")
            break
        except OSError:
            if attempt == tries:
                raise
            time.sleep(2 * attempt)
    CACHE.mkdir(exist_ok=True)
    cached.write_text(body, encoding="utf-8")
    return json.loads(body)


# ---------------------------------------------------------------- matches
def fetch_matches(season):
    out = []
    for m in get_json(f"https://api.openligadb.de/getmatchdata/bl1/{season}"):
        final = [r for r in m["matchResults"] if r["resultTypeID"] == 2]
        if m["matchIsFinished"] and final:
            out.append([season, m["group"]["groupOrderID"], m["matchDateTime"][:10],
                        club_name(m["team1"]["teamName"].replace("München", "Munich")),
                        club_name(m["team2"]["teamName"].replace("München", "Munich")),
                        final[0]["pointsTeam1"], final[0]["pointsTeam2"]])
    return out


# ---------------------------------------------------------------- coach changes
def fetch_pages():
    """All season pages in one API query (plus continuations): {season: wikitext}."""
    titles = "|".join(f"{s}–{(s + 1) % 100:02d} Bundesliga" for s in SEASONS)
    pages, cont = {}, {}
    while True:
        d = get_json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
            "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "titles": titles, **cont}))
        for p in d["query"]["pages"]:
            if p.get("revisions"):
                pages[int(p["title"][:4])] = p["revisions"][0]["slots"]["main"]["content"]
        if "continue" not in d:
            return pages
        cont = d["continue"]


def clean(text):
    text = re.sub(r"\{\{(?:flagicon|flag icon|efn)[^{}]*\}\}", "", text, flags=re.I)
    text = re.sub(r"\{\{(?:Tooltip|Abbr)\|([^|{}]*)\|[^{}]*\}\}", r"\1", text, flags=re.I)
    text = re.sub(r"\{\{sortname\|([^|{}]*)\|([^|{}]*)[^{}]*\}\}", r"\1 \2", text, flags=re.I)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"<br\s*/?>", " / ", text)
    return " ".join(re.sub(r"<[^>]+>|'{2,}", "", text).split())


def table_grid(wikitext):
    """Expand a wikitext table into a full grid, honouring rowspan and colspan."""
    grid, pending = [], {}
    wikitext = re.sub(r"^\|\}.*$", "", wikitext, flags=re.M)
    for block in re.split(r"^\|-.*$", wikitext, flags=re.M):
        cells = []
        for line in block.split("\n"):
            if line[:1] in "|!" and line[:2] not in ("|}", "{|") and line.strip():
                cells += re.split(r"\|\||!!", line[1:])
            elif cells and not line.startswith("{|"):
                cells[-1] += " " + line
        if not cells:
            continue
        row, col = [], 0
        while cells or col in pending:
            if col in pending:
                text, left = pending.pop(col)
                row.append(text)
                if left > 1:
                    pending[col] = (text, left - 1)
                col += 1
                continue
            raw, rs, cs = cells.pop(0), 1, 1
            m = re.match(r"([^|\[\]{}]*)\|(?!\|)", raw)
            if m:  # cell attributes such as rowspan="2" |
                attrs, raw = m.group(1), raw[m.end():]
                r = re.search(r"rowspan\s*=\s*\"?(\d+)", attrs)
                c = re.search(r"colspan\s*=\s*\"?(\d+)", attrs)
                rs, cs = int(r.group(1)) if r else 1, int(c.group(1)) if c else 1
            for _ in range(cs):
                row.append(clean(raw))
                if rs > 1:
                    pending[col] = (clean(raw), rs - 1)
                col += 1
        grid.append(row)
    return grid


def parse_date(text):
    m = re.search(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})", text)
    return datetime.strptime(" ".join(m.groups()), "%d %B %Y").date().isoformat() if m else ""


def parse_changes(season, page):
    page = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", page, flags=re.S)
    start = re.search(r"^=+\s*(?:Managerial|Coaching) changes\s*=+", page, re.M | re.I).end()
    table = page[page.index("{|", start):]
    grid = table_grid(table[:table.index("\n|}")])
    heads = [h.lower() for h in grid[0]]
    find = lambda *words: next(i for i, h in enumerate(heads) if any(w in h for w in words))
    team, out, manner = find("team", "club"), find("outgoing"), find("manner")
    pos, new = find("position"), find("incoming", "replaced")
    departed = pos - 1  # the (last) departure-date column always precedes the position
    rows = []
    for r in grid[1:]:
        if len(r) > new and club_name(r[team]) and parse_date(r[departed]):
            rows.append([season, club_name(r[team]), r[out], r[manner],
                         parse_date(r[departed]), r[pos], r[new]])
    return rows


def save(name, header, rows):
    with open(DATA / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header.split())
        w.writerows(rows)
    print(f"{name}: {len(rows)} rows")


def main():
    DATA.mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool:  # modest: both services are free and shared
        pages = pool.submit(fetch_pages)
        matches = [r for s in pool.map(fetch_matches, SEASONS) for r in s]
        pages = pages.result()
    changes = [r for s in SEASONS for r in parse_changes(s, pages[s])]
    save("matches.csv", "season matchday date home away home_goals away_goals", matches)
    save("coach_changes.csv", "season team outgoing manner departed position incoming", changes)


if __name__ == "__main__":
    main()
