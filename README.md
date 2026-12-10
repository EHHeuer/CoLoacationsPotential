# Colocation-Potenzial für E-Lkw-Ladehubs in Deutschland

Statische GitLab-Page, die das Marktstammdatenregister (MaStR) nach Erzeugungsanlagen und Batteriespeichern ab 4 MW
durchsucht. Für jeden Standort prüft sie die Nähe zu

- Autobahn-Anschlussstellen,
- Abfahrten an Kraftfahrstraßen und Knotenpunkten von Bundesstraßen,
- Industriegebieten und
- Rastanlagen/Autohöfen (nur zur Information).

Die Referenzdaten stammen aus OpenStreetMap über die Overpass API. Hintergrund ist das Konzept der *integrierten
Energie-Hubs*: Ein Ladehub teilt sich den Netzanschluss mit Wind, PV und Speicher (Cable Pooling), statt Jahre auf einen
eigenen Anschluss zu warten.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `data/raw/mastr_stromerzeuger.csv` | MaStR-Auszug (Stromerzeugungseinheiten ≥ 4 MW) |
| `scripts/fetch_osm.py` | Overpass-Abfragen je Bundesland, Cache in `data/osm/` |
| `scripts/analyze.py` | Filter, Standortbildung, Distanzen, Score, Export nach `public/data/` |
| `scripts/build_basemap.py` | Eingebettete Grundkarte (Grenzen, Autobahnen, Bundesstraßen, Großstädte) nach `public/data/basemap.json` |
| `public/index.html` | Animierte Startseite: Intro, Kartenaufbau mit Sound (Web Audio, ohne Audiodateien), Erklärung des integrierten Energie-Hubs |
| `public/karte.html` | Interaktive Auswertung: Karte, Filter, Top-Standorte, Diagramme, Standortliste, Methodik (Leaflet, ohne Build-Schritt) |
| `.gitlab-ci.yml` | Job `pages` veröffentlicht `public/`. Der manuelle Job `refresh-data` erzeugt die Daten neu. |

## Lokal ausführen

```bash
pip install -r requirements.txt
```

```bash
python scripts/fetch_osm.py     # lädt nur fehlende Dateien, mit --force alles neu
```

```bash
python scripts/analyze.py && python scripts/build_basemap.py
```

```bash
python -m http.server -d public 8000
```

## Methodik in Kürze

1. **Filter:** Einheiten *in Betrieb* oder *in Planung*: Wind an Land, PV, Batteriespeicher, Biomasse, Wasser,
   Geothermie und Klärschlamm. Ausgeschlossen sind Offshore-Wind, konventionelle Kraftwerke, Pumpspeicher und
   Einheiten ohne Koordinate.
2. **Standorte:** Einheiten, die verkettet höchstens 600 m auseinander liegen, bilden einen Standort. Alle Distanzen werden
   vom Leistungsschwerpunkt des Standorts gemessen. Die nächstgelegene Anlage wird zusätzlich ausgewiesen.
3. **Score (0–100):** 50 % Verkehr, 20 % Industrie, 20 % Leistung, 10 % Hybrid (Speicher und Erzeugung).
   Daraus ergeben sich die Klassen A (≥ 65), B (≥ 45), C (≥ 25) und D.

Die Parameter stehen oben in `scripts/analyze.py`. Alle Distanzen sind Luftlinie.

## Karte ohne API

Die Seite lädt zur Laufzeit nur eigene statische Dateien, auch die Schriften (Archivo und Inter, selbst gehostet in `public/vendor/fonts/`). Die Grundkarte ist ein vereinfachter OSM-Auszug
(`public/data/basemap.json`). Er entsteht beim Build einmalig über Overpass, ohne API-Schlüssel. Die Kacheln von
openstreetmap.de dienen als Hintergrund, solange `basemap.json` fehlt, und brauchen ebenfalls keinen Schlüssel.

## Lizenzen

MaStR: Datenlizenz Deutschland – Namensnennung 2.0. OSM-Daten: © OpenStreetMap-Mitwirkende, ODbL.
Leaflet: BSD-2-Clause. Schriften Archivo und Inter: SIL Open Font License 1.1. Kartenkacheln: openstreetmap.de (© OpenStreetMap-Mitwirkende).
