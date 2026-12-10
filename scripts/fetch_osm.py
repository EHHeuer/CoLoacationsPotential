#!/usr/bin/env python3
"""Lädt die Standort-Referenzdaten aus OpenStreetMap über die Overpass-API.

Pro Bundesland und Layer wird eine Abfrage gestellt und das Ergebnis unter
data/osm/<layer>_<land>.json zwischengespeichert. Vorhandene Dateien werden
übersprungen (mit --force neu laden).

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
             analyze.py erzeugt daraus die vereinfachte public/data/basemap.json.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

# Öffentliche Overpass-Instanzen, der Reihe nach probiert (kein API-Schlüssel nötig)
ENDPOINTS = os.environ.get("OVERPASS_URLS", ",".join([
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
])).split(",")
OUT = Path(__file__).resolve().parent.parent / "data" / "osm"

LAENDER = ["DE-BW", "DE-BY", "DE-BE", "DE-BB", "DE-HB", "DE-HH", "DE-HE", "DE-MV",
           "DE-NI", "DE-NW", "DE-RP", "DE-SL", "DE-SN", "DE-ST", "DE-SH", "DE-TH"]

AREA = 'area["ISO3166-2"="{land}"][admin_level=4]->.a;'

QUERIES = {
    "as_bab": AREA + """
way[highway=motorway](area.a)->.m;
node(w.m)[highway=motorway_junction];
out;""",
    "as_trunk": AREA + """
way[highway=trunk](area.a)->.t;
node(w.t)[highway=motorway_junction];
out;""",
    "b_knoten": AREA + r"""
way[highway~"^(motorway|trunk|primary)$"][ref~"(^|;) *B ?[0-9]"](area.a)->.b;
node(w.b)->.bn;
way(bn.bn)[highway~"^(motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified)$"]->.x;
(.x; - .b;)->.o;
node(w.o)->.on;
node.bn.on;
out skel;""",
    "industrie": AREA + """
wr[landuse=industrial](area.a);
out tags bb;""",
    "rast": AREA + """
nwr[highway~"^(services|rest_area)$"](area.a);
out tags center;""",
    # ---- Grundkarte (wird in analyze.py vereinfacht nach public/data/basemap.json)
    "karte_grenze": """
relation["ISO3166-2"="{land}"][admin_level=4][boundary=administrative];
out skel geom;""",
    "karte_autobahn": AREA + """
way[highway=motorway](area.a);
out skel geom;""",
    "karte_bstrasse": AREA + r"""
way[highway~"^(trunk|primary)$"][ref~"(^|;) *B ?[0-9]"](area.a);
out skel geom;""",
    "karte_orte": AREA + """
node[place=city](area.a);
out;""",
}


def run(query: str, retries: int = 9) -> dict:
    q = "[out:json][timeout:900][maxsize:1073741824];" + query
    body = urllib.parse.urlencode({"data": q}).encode()
    wait = 30
    for attempt in range(1, retries + 1):
        try:
            endpoint = ENDPOINTS[(attempt - 1) % len(ENDPOINTS)]
            req = urllib.request.Request(endpoint, data=body, headers={
                "User-Agent": "colocation-potential-analysis/1.0"})
            with urllib.request.urlopen(req, timeout=1000) as r:
                data = json.load(r)
            if "remark" in data and "error" in data["remark"].lower():
                raise RuntimeError(data["remark"])
            return data
        except Exception as e:  # noqa: BLE001
            print(f"    Versuch {attempt} ({endpoint}) fehlgeschlagen: {e}", file=sys.stderr)
            if attempt == retries:
                raise
            time.sleep(wait if attempt % len(ENDPOINTS) == 0 else 2)
            wait = min(wait * 2, 300)
    raise RuntimeError("unreachable")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--layer", nargs="*", default=list(QUERIES))
    ap.add_argument("--land", nargs="*", default=LAENDER)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for layer in args.layer:
        for land in args.land:
            f = OUT / f"{layer}_{land}.json"
            if f.exists() and not args.force:
                continue
            t0 = time.time()
            print(f"{layer:10s} {land} ...", flush=True)
            data = run(QUERIES[layer].format(land=land))
            n = len(data.get("elements", []))
            f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
            print(f"    {n} Elemente, {time.time() - t0:.0f}s", flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
