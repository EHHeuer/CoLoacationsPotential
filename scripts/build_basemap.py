#!/usr/bin/env python3
"""Erzeugt die eingebettete Grundkarte public/data/basemap.json aus den OSM-Rohdaten.

Eingabe: data/osm/karte_*_DE-*.json (scripts/fetch_osm.py --layer karte_grenze
karte_autobahn karte_bstrasse karte_orte)

Die Linien werden zusammengefügt, vereinfacht und auf 4 Nachkommastellen gerundet
(rund 10 m). Die Seite zeichnet sie als Vektorebenen. Sie braucht dafür weder Kacheln
noch eine API.
"""
import json
from pathlib import Path

from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge

ROOT = Path(__file__).resolve().parent.parent
OSM = ROOT / "data" / "osm"
OUT = ROOT / "public" / "data" / "basemap.json"

# Vereinfachungstoleranz in Grad (0,001° ≈ 70–110 m)
TOL = {"grenze": 0.0015, "autobahn": 0.0008, "bstrasse": 0.0012}


def ways(layer):
    seen = set()
    for f in sorted(OSM.glob(f"karte_{layer}_DE-*.json")):
        for e in json.loads(f.read_text())["elements"]:
            if e["type"] == "way" and "geometry" in e:
                items = [(e["id"], e["geometry"])]
            elif e["type"] == "relation":
                items = [(m.get("ref"), m["geometry"]) for m in e.get("members", [])
                         if m.get("type") == "way" and "geometry" in m and m.get("role") in ("outer", "")]
            else:
                continue
            for wid, geom in items:
                if wid in seen or len(geom) < 2:
                    continue
                seen.add(wid)
                yield [(p["lon"], p["lat"]) for p in geom if p]


def lines(layer):
    merged = linemerge(MultiLineString([LineString(c) for c in ways(layer)]))
    parts = merged.geoms if hasattr(merged, "geoms") else [merged]
    out = []
    for g in parts:
        g = g.simplify(TOL[layer], preserve_topology=False)
        coords = [[round(y, 4), round(x, 4)] for x, y in g.coords]
        if len(coords) >= 2:
            out.append(coords)
    return out


def orte():
    out, seen = [], set()
    for f in sorted(OSM.glob("karte_orte_DE-*.json")):
        for e in json.loads(f.read_text())["elements"]:
            t = e.get("tags", {})
            if e["id"] in seen or "name" not in t:
                continue
            seen.add(e["id"])
            try:
                ew = int(str(t.get("population", "0")).replace(".", "").replace(" ", ""))
            except ValueError:
                ew = 0
            out.append([round(e["lat"], 4), round(e["lon"], 4), t["name"], ew])
    return sorted(out, key=lambda o: -o[3])


def main():
    if not any(OSM.glob("karte_grenze_DE-*.json")):
        print("Keine Rohdaten für die Grundkarte gefunden, basemap.json bleibt unverändert.")
        return
    data = {"grenze": lines("grenze"), "autobahn": lines("autobahn"),
            "bstrasse": lines("bstrasse"), "orte": orte()}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print({k: len(v) for k, v in data.items()}, f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
