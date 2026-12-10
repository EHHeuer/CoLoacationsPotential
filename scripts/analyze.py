#!/usr/bin/env python3
"""Colocation-Potenzialanalyse: MaStR-Erzeugungseinheiten x OSM-Standortmerkmale.

Eingaben
  data/raw/mastr_stromerzeuger.csv   MaStR-Export (Einheiten >= 4 MW)
  data/osm/*.json                    Overpass-Ergebnisse (scripts/fetch_osm.py)

Ausgaben (für die Seite in public/)
  public/data/sites.json      Standorte (geclusterte Einheiten) mit Distanzen und Score
  public/data/layers.json     Referenzpunkte für die Karte (Anschlussstellen usw.)
  public/data/summary.json    Kennzahlen und Aggregationen
  public/data/standorte.csv   Download-Tabelle
"""
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "mastr_stromerzeuger.csv"
OSM = ROOT / "data" / "osm"
OUT = ROOT / "public" / "data"

# ---------------------------------------------------------------- Parameter
CLUSTER_RADIUS_M = 600      # Einheiten in dieser Nähe (verkettet) bilden einen Standort
STATUS_OK = {"In Betrieb", "In Planung"}
EE_WEITERE = {"Biomasse", "Wasser", "Geothermie", "Klärschlamm"}

# Score-Gewichte (Summe 1)
W_VERKEHR, W_INDUSTRIE, W_LEISTUNG, W_HYBRID = 0.50, 0.20, 0.20, 0.10
KLASSEN = [("A", 65), ("B", 45), ("C", 25), ("D", -1)]

TO_M = Transformer.from_crs("EPSG:4326", "EPSG:3035", always_xy=True)


def num(s):
    if s is None or s == "":
        return None
    try:
        return float(s.replace(".", "").replace(",", ".")) if s.count(",") else float(s)
    except ValueError:
        return None


def rd(x, n=2):
    x = float(x)
    return round(x, n) if math.isfinite(x) else None


def ramp(d, full, zero):
    """1 bei d <= full, linear auf 0 bei d >= zero (Distanzen in km)."""
    if d is None or not math.isfinite(d):
        return 0.0
    return float(min(1.0, max(0.0, (zero - d) / (zero - full))))


# ---------------------------------------------------------------- MaStR laden
def load_units():
    funnel = Counter()
    units = []
    with RAW.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            funnel["gesamt"] += 1
            st = r["Betriebs-Status"]
            et = r["Energieträger"]
            if st not in STATUS_OK:
                funnel["x_status"] += 1
                continue
            if et == "Wind":
                if r["Wind an Land oder auf See"] == "Windenergie auf See":
                    funnel["x_offshore"] += 1
                    continue
                grp = "wind"
            elif et == "Solare Strahlungsenergie":
                grp = "pv"
            elif et == "Speicher":
                if r["Speichertechnologie"] != "Batterie":
                    funnel["x_pumpspeicher"] += 1
                    continue
                grp = "bess"
            elif et in EE_WEITERE:
                grp = "other"
            else:
                funnel["x_konventionell"] += 1
                continue
            lat = num(r["Koordinate: Breitengrad (WGS84)"])
            lon = num(r["Koordinate: Längengrad (WGS84)"])
            if lat is None or lon is None or not (47 < lat < 55.2 and 5.5 < lon < 15.5):
                funnel["x_koordinate"] += 1
                continue
            funnel["geeignet"] += 1
            units.append({
                "id": r["MaStR-Nr. der Einheit"],
                "name": r["Anzeige-Name der Einheit"],
                "park": r["Name des Windparks"] or r["Name des Solarparks"],
                "status": st,
                "grp": grp,
                "et": et,
                "kw": num(r["Bruttoleistung der Einheit"]) or 0.0,
                "kwh": num(r["Nutzbare Speicherkapazität in kWh"]) or 0.0,
                "pv_art": r["Art der Solaranlage"],
                "lat": lat, "lon": lon,
                "land": r["Bundesland"], "kreis": r["Landkreis"], "gemeinde": r["Gemeinde"],
                "betreiber": r["Name des Anlagenbetreibers (nur Org.)"],
                "vnb": r["Name des Anschluss-Netzbetreibers"],
                "spannung": r["Spannungsebene"],
                "ibn": r["Inbetriebnahmedatum der Einheit"] or r["Datum der geplanten Inbetriebnahme"],
            })
    return units, funnel


# ---------------------------------------------------------------- OSM laden
# Autobahnkreuze und -dreiecke verbinden nur Autobahnen: dort gibt es keine Abfahrt ins Umland
KREUZ = re.compile(r"\b(Kreuz|Dreieck|Autobahnkreuz|Autobahndreieck|AK|AD)\b")


def load_points(layer, ohne_kreuze=False):
    """Punkte (lat, lon, label) aus Node-/Center-Ausgaben."""
    pts = []
    for f in sorted(OSM.glob(f"{layer}_*.json")):
        for e in json.loads(f.read_text())["elements"]:
            if "lat" in e:
                lat, lon = e["lat"], e["lon"]
            elif "center" in e:
                lat, lon = e["center"]["lat"], e["center"]["lon"]
            else:
                continue
            t = e.get("tags", {})
            label = " ".join(x for x in [t.get("ref", ""), t.get("name", "")] if x).strip()
            if ohne_kreuze and KREUZ.search(t.get("name", "")):
                continue
            pts.append((e["type"][0] + str(e["id"]), lat, lon, label))
    seen, out = set(), []
    for p in pts:  # Elemente an Landesgrenzen kommen doppelt vor
        if p[0] not in seen:
            seen.add(p[0])
            out.append(p)
    return out


def load_industry(min_ha=2.0):
    out, seen = [], set()
    for f in sorted(OSM.glob("industrie_*.json")):
        for e in json.loads(f.read_text())["elements"]:
            key = e["type"][0] + str(e["id"])
            if key in seen or "bounds" not in e:
                continue
            seen.add(key)
            b = e["bounds"]
            x0, y0 = TO_M.transform(b["minlon"], b["minlat"])
            x1, y1 = TO_M.transform(b["maxlon"], b["maxlat"])
            ha = abs(x1 - x0) * abs(y1 - y0) / 1e4
            if ha < min_ha:
                continue
            t = e.get("tags", {})
            out.append({"id": key, "x0": min(x0, x1), "x1": max(x0, x1), "y0": min(y0, y1),
                        "y1": max(y0, y1), "ha": ha,
                        "lat": (b["minlat"] + b["maxlat"]) / 2, "lon": (b["minlon"] + b["maxlon"]) / 2,
                        "name": t.get("name") or t.get("operator") or ""})
    return out


class Nearest:
    """Nächster Punkt einer Referenzmenge, Distanz in km."""

    def __init__(self, pts):
        self.pts = pts
        if pts:
            x, y = TO_M.transform([p[2] for p in pts], [p[1] for p in pts])
            self.tree = cKDTree(np.c_[x, y])
        else:
            self.tree = None

    def query(self, xy):
        if self.tree is None:
            return np.full(len(xy), np.inf), np.full(len(xy), -1)
        d, i = self.tree.query(xy)
        return d / 1000.0, i


def industry_distance(ind, xy, k=25):
    """Abstand zur nächsten Industriefläche (Bounding-Box-Rand, 0 = innerhalb)."""
    if not ind:
        return np.full(len(xy), np.inf), np.full(len(xy), -1)
    cx = np.array([(i["x0"] + i["x1"]) / 2 for i in ind])
    cy = np.array([(i["y0"] + i["y1"]) / 2 for i in ind])
    tree = cKDTree(np.c_[cx, cy])
    x0 = np.array([i["x0"] for i in ind]); x1 = np.array([i["x1"] for i in ind])
    y0 = np.array([i["y0"] for i in ind]); y1 = np.array([i["y1"] for i in ind])
    _, idx = tree.query(xy, k=min(k, len(ind)))
    dx = np.maximum.reduce([x0[idx] - xy[:, [0]], np.zeros(idx.shape), xy[:, [0]] - x1[idx]])
    dy = np.maximum.reduce([y0[idx] - xy[:, [1]], np.zeros(idx.shape), xy[:, [1]] - y1[idx]])
    d = np.hypot(dx, dy)
    j = d.argmin(axis=1)
    rows = np.arange(len(xy))
    return d[rows, j] / 1000.0, idx[rows, j]


# ---------------------------------------------------------------- Clustering
def cluster(xy, r):
    parent = np.arange(len(xy))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in cKDTree(xy).query_pairs(r):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return np.array([find(i) for i in range(len(xy))])


def most_common(vals):
    vals = [v for v in vals if v]
    return Counter(vals).most_common(1)[0][0] if vals else ""


SPANNUNG_RANG = ["Höchstspannung", "Umspannebene Höchstspannung/Hochspannung", "Hochspannung",
                 "Umspannebene Hochspannung/Mittelspannung", "Mittelspannung",
                 "Umspannebene Mittelspannung/Niederspannung", "Niederspannung"]
SPANNUNG_KURZ = {"Höchstspannung": "HöS", "Umspannebene Höchstspannung/Hochspannung": "HöS/HS",
                 "Hochspannung": "HS", "Umspannebene Hochspannung/Mittelspannung": "HS/MS",
                 "Mittelspannung": "MS", "Umspannebene Mittelspannung/Niederspannung": "MS/NS",
                 "Niederspannung": "NS"}


def spannung(vals):
    best = None
    for v in vals:
        for part in v.split(", "):
            part = part.split(" (")[0]
            if part in SPANNUNG_RANG and (best is None or SPANNUNG_RANG.index(part) < SPANNUNG_RANG.index(best)):
                best = part
    return SPANNUNG_KURZ.get(best, "–")


def main():
    units, funnel = load_units()
    uxy = np.c_[TO_M.transform([u["lon"] for u in units], [u["lat"] for u in units])]

    # Referenzlayer
    as_bab = load_points("as_bab", ohne_kreuze=True)
    as_trunk = load_points("as_trunk", ohne_kreuze=True)
    b_kn = load_points("b_knoten")
    rast = load_points("rast")
    ind = load_industry()
    print(f"OSM: {len(as_bab)} AS Autobahn, {len(as_trunk)} AS Kraftfahrstraße, "
          f"{len(b_kn)} B-Knoten, {len(ind)} Industrieflächen, {len(rast)} Rastanlagen")

    n_bab, n_trunk, n_b, n_rast = Nearest(as_bab), Nearest(as_trunk), Nearest(b_kn), Nearest(rast)
    d_bab, i_bab = n_bab.query(uxy)
    d_trunk, i_trunk = n_trunk.query(uxy)
    d_b, _ = n_b.query(uxy)
    d_rast, i_rast = n_rast.query(uxy)
    d_ind, i_ind = industry_distance(ind, uxy)

    labels = cluster(uxy, CLUSTER_RADIUS_M)
    groups = defaultdict(list)
    for k, lab in enumerate(labels):
        groups[lab].append(k)

    # Leistungsschwerpunkte aller Standorte und ihre Distanzen in einem Durchgang
    glist = list(groups.items())
    cll = np.array([[np.average([units[k]["lat"] for k in idx], weights=[units[k]["kw"] for k in idx]),
                     np.average([units[k]["lon"] for k in idx], weights=[units[k]["kw"] for k in idx])]
                    for _, idx in glist])
    cxy_all = np.c_[TO_M.transform(cll[:, 1], cll[:, 0])]
    c_bab, ci_bab = n_bab.query(cxy_all)
    c_trunk, ci_trunk = n_trunk.query(cxy_all)
    c_b, _ = n_b.query(cxy_all)
    c_rast, ci_rast = n_rast.query(cxy_all)
    c_ind, ci_ind = industry_distance(ind, cxy_all)

    sites = []
    for gi, (lab, idx) in enumerate(glist):
        us = [units[k] for k in idx]
        mw = defaultdict(float)
        for u in us:
            mw[u["grp"]] += u["kw"] / 1000
        tot = sum(mw.values())
        lat = float(np.average([u["lat"] for u in us], weights=[u["kw"] for u in us]))
        lon = float(np.average([u["lon"] for u in us], weights=[u["kw"] for u in us]))
        # Distanzen werden vom Leistungsschwerpunkt des Standorts gemessen. Bei großen Parks
        # liegt der Netzverknüpfungspunkt meist eher dort als an der äußersten Anlage.
        cxy = cxy_all[gi:gi + 1]
        ext = float(max(np.hypot(*(uxy[k] - cxy[0])) for k in idx)) / 1000
        cb, ct, cbk, cr, ci = [c_bab[gi]], [c_trunk[gi]], [c_b[gi]], [c_rast[gi]], [c_ind[gi]]
        ib, it, ir, ii = int(ci_bab[gi]), int(ci_trunk[gi]), int(ci_rast[gi]), int(ci_ind[gi])
        kb = min(idx, key=lambda k: d_bab[k])  # nächstgelegene Einheit (nur zur Information)
        s = {
            "lat": round(lat, 5), "lon": round(lon, 5),
            "mw": round(tot, 2),
            "wind": round(mw["wind"], 2), "pv": round(mw["pv"], 2),
            "bess": round(mw["bess"], 2), "other": round(mw["other"], 2),
            "kwh": round(sum(u["kwh"] for u in us)),
            "n": len(us),
            "betrieb": round(sum(u["kw"] for u in us if u["status"] == "In Betrieb") / 1000, 2),
            "name": most_common([u["park"] for u in us]) or max(us, key=lambda u: u["kw"])["name"],
            "betreiber": most_common([u["betreiber"] for u in us]),
            "vnb": most_common([u["vnb"] for u in us]),
            "spannung": spannung([u["spannung"] for u in us]),
            "land": most_common([u["land"] for u in us]),
            "kreis": most_common([u["kreis"] for u in us]),
            "gemeinde": most_common([u["gemeinde"] for u in us]),
            "mastr": max(us, key=lambda u: u["kw"])["id"],
            "ext": round(ext, 2),
            "d_as": rd(cb[0]),
            "as": as_bab[ib][3] if ib >= 0 else "",
            "as_ll": [round(as_bab[ib][1], 5), round(as_bab[ib][2], 5)] if ib >= 0 else None,
            "d_as_min": rd(d_bab[kb]),
            "min_ll": [round(units[kb]["lat"], 5), round(units[kb]["lon"], 5)],
            "d_kfs": rd(ct[0]),
            "kfs": as_trunk[it][3] if it >= 0 else "",
            "d_b": rd(cbk[0]),
            "d_ind": rd(ci[0]),
            "ind": (ind[ii]["name"] if ii >= 0 else ""),
            "ind_ha": (round(ind[ii]["ha"]) if ii >= 0 else 0),
            "d_rast": rd(cr[0]),
            "rast": rast[ir][3] if ir >= 0 else "",
        }
        # ------------------------------------------------ Scoring
        sv = max(ramp(s["d_as"], 1, 5), 0.85 * ramp(s["d_kfs"], 1, 5), 0.6 * ramp(s["d_b"], 0.5, 3))
        si = ramp(s["d_ind"], 0.5, 3)
        sl = min(1.0, max(0.0, math.log(max(tot, 4) / 4) / math.log(100 / 4)))
        carriers = sum(1 for g in ("wind", "pv", "bess", "other") if mw[g] > 0)
        sh = 1.0 if mw["bess"] > 0 and carriers > 1 else 0.7 if mw["bess"] > 0 or carriers > 1 else 0.0
        score = 100 * (W_VERKEHR * sv + W_INDUSTRIE * si + W_LEISTUNG * sl + W_HYBRID * sh)
        s.update({"s_v": round(sv, 2), "s_i": round(si, 2), "s_l": round(sl, 2), "s_h": round(sh, 2),
                  "score": round(score, 1),
                  "klasse": next(k for k, t in KLASSEN if score >= t)})
        s["typ"] = ("hybrid" if carriers > 1 else
                    "wind" if mw["wind"] else "pv" if mw["pv"] else "bess" if mw["bess"] else "other")
        sites.append(s)

    sites.sort(key=lambda s: -s["score"])
    for i, s in enumerate(sites, 1):
        s["id"] = i

    # ---------------------------------------------------------- Aggregationen
    def agg(key):
        a = defaultdict(lambda: {k: {"n": 0, "mw": 0.0} for k, _ in KLASSEN})
        for s in sites:
            c = a[s[key]][s["klasse"]]
            c["n"] += 1
            c["mw"] += s["mw"]
        return {k: {kl: {"n": v["n"], "mw": round(v["mw"], 1)} for kl, v in d.items()} for k, d in a.items()}

    bins = [0, 1, 2, 3, 5, 10, 20, 1e9]
    bin_lab = ["< 1", "1–2", "2–3", "3–5", "5–10", "10–20", "> 20"]

    def hist(key):
        h = [0] * len(bin_lab)
        for s in sites:
            for j in range(len(bin_lab)):
                if s[key] is not None and bins[j] <= s[key] < bins[j + 1]:
                    h[j] += 1
                    break
        return h

    summary = {
        "stand": date.today().isoformat(),
        "funnel": dict(funnel),
        "parameter": {"cluster_radius_m": CLUSTER_RADIUS_M,
                      "gewichte": {"verkehr": W_VERKEHR, "industrie": W_INDUSTRIE,
                                   "leistung": W_LEISTUNG, "hybrid": W_HYBRID},
                      "klassen": {k: t for k, t in KLASSEN}},
        "osm": {"as_bab": len(as_bab), "as_kfs": len(as_trunk), "b_knoten": len(b_kn),
                "industrie": len(ind), "rast": len(rast)},
        "n_sites": len(sites),
        "mw_total": round(sum(s["mw"] for s in sites), 1),
        "klassen": {k: {"n": sum(1 for s in sites if s["klasse"] == k),
                        "mw": round(sum(s["mw"] for s in sites if s["klasse"] == k), 1)} for k, _ in KLASSEN},
        "nach_land": agg("land"),
        "nach_typ": agg("typ"),
        "hist_labels": bin_lab,
        "hist_as": hist("d_as"),
        "hist_ind": hist("d_ind"),
        "hist_b": hist("d_b"),
        "korridor": {r: {"n": sum(1 for s in sites if (s["d_as"] or 1e9) <= r),
                         "mw": round(sum(s["mw"] for s in sites if (s["d_as"] or 1e9) <= r), 1)} for r in (1, 2, 3, 5)},
    }

    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["id", "klasse", "score", "name", "typ", "mw", "wind", "pv", "bess", "other", "kwh", "n",
            "betrieb", "lat", "lon", "ext", "land", "kreis", "gemeinde", "betreiber", "vnb", "spannung", "mastr",
            "d_as", "as", "as_ll", "d_as_min", "min_ll", "d_kfs", "kfs", "d_b", "d_ind", "ind", "ind_ha", "d_rast", "rast",
            "s_v", "s_i", "s_l", "s_h"]
    (OUT / "sites.json").write_text(json.dumps({"cols": cols, "rows": [[s[c] for c in cols] for s in sites]},
                                               ensure_ascii=False, separators=(",", ":")))
    layers = {
        "as_bab": [[round(p[1], 5), round(p[2], 5), p[3]] for p in as_bab],
        "as_kfs": [[round(p[1], 5), round(p[2], 5), p[3]] for p in as_trunk],
        "rast": [[round(p[1], 5), round(p[2], 5), p[3]] for p in rast],
        "industrie": [[round(i["lat"], 5), round(i["lon"], 5), i["name"], round(i["ha"])] for i in ind if i["ha"] >= 10],
    }
    (OUT / "layers.json").write_text(json.dumps(layers, ensure_ascii=False, separators=(",", ":")))
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    with (OUT / "standorte.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([c for c in cols if c not in ("as_ll", "min_ll")])
        for s in sites:
            w.writerow([str(s[c]).replace(".", ",") if isinstance(s[c], float) else s[c]
                        for c in cols if c not in ("as_ll", "min_ll")])

    print(json.dumps({k: summary[k] for k in ("funnel", "n_sites", "mw_total", "klassen", "korridor")},
                     ensure_ascii=False, indent=1))
    big = Counter(labels).most_common(3)
    print("größte Cluster (Einheiten):", [c for _, c in big])


if __name__ == "__main__":
    main()
