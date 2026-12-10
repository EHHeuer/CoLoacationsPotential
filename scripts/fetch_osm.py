#!/usr/bin/env python3
"""Lädt die Standort-Referenzdaten aus OpenStreetMap über die Overpass-API.

Deutschland wird in Kacheln von 1° x 1° zerlegt. Je Kachel laufen wenige gebündelte
Abfragen. Kleine Abfragen kommen auch durch, wenn öffentliche Overpass-Server
ausgelastet sind. Mehrere Layer einer Abfrage werden mit Trennelementen
(`make sep l=...`) markiert und getrennt gespeichert:

  data/osm/<layer>_T<lat>_<lon>.json

Vorhandene Dateien werden übersprungen (mit --force neu laden).

Layer:
  as_bab     Autobahn-Anschlussstellen (highway=motorway_junction auf highway=motorway)
  as_trunk   Abfahrten an Kraftfahrstraßen / autobahnähnlichen Bundesstraßen
             (highway=motorway_junction auf highway=trunk)
  b_knoten   Knotenpunkte von Bundesstraßen (ref "B ...") mit anderen
             klassifizierten Straßen, also die Zufahrten zur Bundesstraße
  industrie  Industriegebiete (landuse=industrial), Bounding-Box je Fläche
  rast       Rastanlagen und Autohöfe (highway=services|rest_area)
  karte_*    Geometrien für die eingebettete Grundkarte (Landesgrenzen, Autobahnen,
             Bundesstraßen, Großstädte). Die Rohdateien sind groß und nicht versioniert;
             build_basemap.py erzeugt daraus die vereinfachte public/data/basemap.json.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Öffentliche Overpass-Instanzen, der Reihe nach probiert (kein API-Schlüssel nötig)
ENDPOINTS = os.environ.get("OVERPASS_URLS", ",".join([
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
])).split(",")
OUT = Path(__file__).resolve().parent.parent / "data" / "osm"

# Kacheln über Deutschland (Süd-West-Ecke, 1° x 1°)
LAT = range(47, 55)
LON = range(5, 15)

LAENDER = ["DE-BW", "DE-BY", "DE-BE", "DE-BB", "DE-HB", "DE-HH", "DE-HE", "DE-MV",
           "DE-NI", "DE-NW", "DE-RP", "DE-SL", "DE-SN", "DE-ST", "DE-SH", "DE-TH"]

ROADS_LOWER = ("motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|"
               "tertiary|tertiary_link|unclassified")
B_REF = '[ref~"(^|;) *B ?[0-9]"]'

# Gruppen je Kachel: Name -> (Layer in Ausgabereihenfolge, Abfrage)
GROUPS = {
    "punkte": (["as_bab", "as_trunk", "rast", "karte_orte"], """
way[highway=motorway]({bb})->.m; node(w.m)[highway=motorway_junction]; out;
make sep l="as_trunk"; out;
way[highway=trunk]({bb})->.t; node(w.t)[highway=motorway_junction]; out;
make sep l="rast"; out;
nwr[highway~"^(services|rest_area)$"]({bb}); out tags center;
make sep l="karte_orte"; out;
node[place=city]({bb}); out;"""),
    "industrie": (["industrie"], """
wr[landuse=industrial]({bb}); out tags bb;"""),
    "b_knoten": (["b_knoten"], """
way[highway~"^(motorway|trunk|primary)$"]""" + B_REF + """({bb})->.b;
node(w.b)->.bn;
way(bn.bn)[highway~"^(""" + ROADS_LOWER + """)$"]->.x;
(.x; - .b;)->.o;
node(w.o)->.on;
node.bn.on;
out skel;"""),
    "linien": (["karte_autobahn", "karte_bstrasse"], """
way[highway=motorway]({bb}); out skel geom;
make sep l="karte_bstrasse"; out;
way[highway~"^(trunk|primary)$"]""" + B_REF + """({bb}); out skel geom;"""),
}

GRENZE = """relation["ISO3166-2"="{land}"][admin_level=4][boundary=administrative]; out skel geom;"""


def run(query: str, retries: int = 12) -> dict:
    q = "[out:json][timeout:170][maxsize:536870912];" + query
    body = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(1, retries + 1):
        endpoint = ENDPOINTS[(attempt - 1) % len(ENDPOINTS)]
        try:
            req = urllib.request.Request(endpoint, data=body, headers={
                "User-Agent": "colocation-potential-analysis/1.0"})
            with urllib.request.urlopen(req, timeout=200) as r:
                data = json.load(r)
            remark = data.get("remark", "")
            if "error" in remark.lower() or "timed out" in remark.lower():
                raise RuntimeError(remark)
            return data
        except Exception as e:  # noqa: BLE001
            print(f"    Versuch {attempt} ({endpoint.split('/')[2]}): {str(e)[:120]}", file=sys.stderr, flush=True)
            if attempt == retries:
                raise
            time.sleep(min(10 * attempt, 90))
    raise RuntimeError("unreachable")


def split(data, layers):
    """Trennt eine Antwort an den `sep`-Elementen in Layer auf."""
    out = {layers[0]: []}
    cur = layers[0]
    for e in data.get("elements", []):
        if e.get("type") == "sep":
            cur = e["tags"]["l"]
            out[cur] = []
        else:
            out[cur].append(e)
    return out


def tile_job(group, lat, lon, force):
    layers, query = GROUPS[group]
    files = {l: OUT / f"{l}_T{lat}_{lon}.json" for l in layers}
    if not force and all(f.exists() for f in files.values()):
        return None
    bb = f"{lat},{lon},{lat + 1},{lon + 1}"
    t0 = time.time()
    parts = split(run(query.format(bb=bb)), layers)
    for l, f in files.items():
        f.write_text(json.dumps({"elements": parts.get(l, [])}, ensure_ascii=False, separators=(",", ":")))
    return f"{group:9s} {lat}/{lon}: " + ", ".join(f"{l}={len(parts.get(l, []))}" for l in layers) + \
        f" ({time.time() - t0:.0f}s)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--group", nargs="*", default=list(GROUPS) + ["grenze"])
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    jobs = [(g, la, lo) for g in args.group if g in GROUPS for la in LAT for lo in LON]
    failed = []
    with ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(tile_job, g, la, lo, args.force): (g, la, lo) for g, la, lo in jobs}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                msg = fut.result()
                if msg:
                    print(f"[{i}/{len(jobs)}] {msg}", flush=True)
            except Exception as e:  # noqa: BLE001
                failed.append(futs[fut])
                print(f"[{i}/{len(jobs)}] FEHLER {futs[fut]}: {e}", flush=True)

    if "grenze" in args.group:
        for land in LAENDER:
            f = OUT / f"karte_grenze_{land}.json"
            if f.exists() and not args.force:
                continue
            try:
                d = run(GRENZE.format(land=land))
                f.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
                print(f"grenze {land}: {len(d.get('elements', []))}", flush=True)
            except Exception as e:  # noqa: BLE001
                failed.append(("grenze", land))
                print(f"FEHLER grenze {land}: {e}", flush=True)

    print(f"FERTIG, {len(failed)} fehlgeschlagen: {failed}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
