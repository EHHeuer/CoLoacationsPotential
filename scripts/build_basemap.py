#!/usr/bin/env python3
"""Erzeugt die eingebettete Grundkarte public/data/basemap.json aus den OSM-Rohdaten.

Eingabe: data/osm/karte_*_*.json (scripts/fetch_osm.py --layer karte_grenze
karte_autobahn karte_bstrasse karte_orte)

Die Linien werden zusammengefügt, vereinfacht und auf 4 Nachkommastellen gerundet
(rund 10 m). Die Seite zeichnet sie als Vektorebenen. Sie braucht dafür weder Kacheln
noch eine API.
"""
import json
from pathlib import Path

from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import linemerge, polygonize, unary_union

ROOT = Path(__file__).resolve().parent.parent
OSM = ROOT / "data" / "osm"
OUT = ROOT / "public" / "data" / "basemap.json"

# Vereinfachungstoleranz in Grad (0,001° ≈ 70–110 m)
TOL = {"grenze": 0.0015, "autobahn": 0.0008, "bstrasse": 0.0012}


def ways(layer):
    seen = set()
    for f in sorted(OSM.glob(f"karte_{layer}_*.json")):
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


def deutschland():
    """Fläche Deutschlands aus den Landesgrenzen, leicht gepuffert (Grenzübergänge bleiben sichtbar)."""
    flaechen = list(polygonize([LineString(c) for c in ways("grenze")]))
    return unary_union(flaechen).buffer(0.03)


def lines(layer, clip=None):
    merged = linemerge(MultiLineString([LineString(c) for c in ways(layer)]))
    if clip is not None:
        merged = merged.intersection(clip)
    parts = merged.geoms if hasattr(merged, "geoms") else [merged]
    parts = [g for g in parts if g.geom_type == "LineString"]
    out = []
    for g in parts:
        g = g.simplify(TOL[layer], preserve_topology=False)
        coords = [[round(y, 4), round(x, 4)] for x, y in g.coords]
        if len(coords) >= 2:
            out.append(coords)
    return out


def orte(clip=None):
    out, seen = [], set()
    for f in sorted(OSM.glob("karte_orte_*.json")):
        for e in json.loads(f.read_text())["elements"]:
            t = e.get("tags", {})
            if e["id"] in seen or "name" not in t:
                continue
            seen.add(e["id"])
            if clip is not None and not clip.contains(Point(e["lon"], e["lat"])):
                continue
            try:
                ew = int(str(t.get("population", "0")).replace(".", "").replace(" ", ""))
            except ValueError:
                ew = 0
            out.append([round(e["lat"], 4), round(e["lon"], 4), t["name"], ew])
    return sorted(out, key=lambda o: -o[3])


def main():
    if not any(OSM.glob("karte_grenze_*.json")):
        print("Keine Rohdaten für die Grundkarte gefunden, basemap.json bleibt unverändert.")
        return
    de = deutschland()
    print(f"Fläche Deutschland: {de.area:.1f} Quadratgrad")
    data = {"grenze": lines("grenze"), "autobahn": lines("autobahn", de),
            "bstrasse": lines("bstrasse", de), "orte": orte(de)}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print({k: len(v) for k, v in data.items()}, f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
