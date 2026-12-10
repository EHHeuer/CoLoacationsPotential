/* Colocation-Potenzial – Frontend (ohne Build-Schritt) */
(() => {
  "use strict";

  const KL = ["A", "B", "C", "D"];
  const KCOL = { A: "#cce3fd", B: "#6aabf1", C: "#2370cd", D: "#1757ac" };
  const TYP = { wind: "Wind", pv: "Photovoltaik", bess: "Batteriespeicher", hybrid: "Hybrid", other: "Weitere EE" };
  const LAYER_STYLE = {
    as_bab: { color: "#f2f6fb", label: "Autobahn-Anschlussstelle" },
    as_kfs: { color: "#8b97a8", label: "Abfahrt Kraftfahrstraße" },
    rast: { color: "#e76624", label: "Rastanlage / Autohof" },
    industrie: { color: "#a78bfa", label: "Industriegebiet ≥ 10 ha" },
  };

  const fmt = (v, d = 0) => v.toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  const km = (v) => (v == null || !isFinite(v) ? "–" : v < 10 ? fmt(v, 1) + " km" : fmt(v, 0) + " km");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (s) => document.querySelector(s);
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const easeOut = (t) => 1 - Math.pow(1 - t, 4);
  function countUp(el, to, dec, suffix = "", dur = 1600) {
    if (REDUCED) { el.textContent = fmt(to, dec) + suffix; return; }
    const t0 = performance.now();
    const step = (now) => { const k = Math.min(1, (now - t0) / dur); el.textContent = fmt(to * easeOut(k), dec) + suffix; if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }
  const RING = 150.8;
  const ring = (score, size = 58) => `<svg class="ring" viewBox="0 0 58 58" width="${size}" height="${size}" aria-hidden="true">
    <circle class="bg" cx="29" cy="29" r="24"/><circle class="fg" cx="29" cy="29" r="24" style="--off:${(RING * (1 - score / 100)).toFixed(1)}"/>
    <text x="29" y="30">${fmt(score, 0)}</text></svg>`;
  // Abschnitte beim Scrollen einblenden
  const io = new IntersectionObserver((es) => es.forEach((e) => {
    if (!e.isIntersecting) return;
    e.target.classList.add("in"); io.unobserve(e.target);
    if (e.target.id === "map") mapIntro();
  }), { threshold: 0.18 });

  let SITES = [], SUM = null, LAYERS = null, BASE = null, FILT = [];
  const state = { kl: new Set(KL), typ: "", status: "", land: "", mw: 4, as: 21, q: "" };
  let metric = "n", sortKey = "id", sortAsc = true, shown = 100;
  let map, siteLayer, siteRenderer, asLine, baseCtl, introDone = false;

  // ------------------------------------------------------------ Laden
  const getJson = (u) => fetch(u).then((r) => r.json());
  // Grundkarte ist optional: fehlt sie, dient der Kachel-Hintergrund als Karte.
  const getBase = () => fetch("data/basemap.json").then((r) => (r.ok ? r.json() : null)).catch(() => null);
  Promise.all([getJson("data/sites.json"), getJson("data/summary.json"), getJson("data/layers.json"), getBase()])
    .then(([s, sum, layers, base]) => {
      BASE = base;
      SITES = s.rows.map((r) => Object.fromEntries(s.cols.map((c, i) => [c, r[i]])));
      SITES.forEach((x) => { x._q = [x.name, x.betreiber, x.gemeinde, x.kreis, x.land, x.mastr, x.as].join(" ").toLowerCase(); });
      SUM = sum; LAYERS = layers;
      init();
    })
    .catch((e) => { $("#meta").textContent = "Fehler beim Laden der Daten: " + e; });

  function init() {
    $("#meta").textContent = `Stand der Auswertung: ${new Date(SUM.stand).toLocaleDateString("de-DE")} · ` +
      `${fmt(SUM.n_sites)} Standorte aus ${fmt(SUM.funnel.geeignet)} MaStR-Einheiten · OSM: ` +
      `${fmt(SUM.osm.as_bab)} Anschlussstellen-Knoten an Autobahnen (je Fahrtrichtung, ohne Kreuze/Dreiecke), ` +
      `${fmt(SUM.osm.b_knoten)} Bundesstraßen-Knoten, ${fmt(SUM.osm.industrie)} Industrieflächen ≥ 2 ha`;
    methodik();
    kpis();
    filtersUI();
    legends();
    initMap();
    update();
    heroFx();
    document.querySelectorAll(".reveal").forEach((el) => io.observe(el));
    io.observe($("#map"));
  }

  // ------------------------------------------------------------ KPIs
  function kpis() {
    const t = SUM, ka = t.klassen.A, kb = t.klassen.B, k3 = t.korridor["3"];
    const tiles = [
      ["Standorte gesamt", t.n_sites, `${fmt(t.mw_total / 1000, 1)} GW installierte bzw. geplante Leistung`, "#8b97a8"],
      ["Klasse A", ka.n, `${fmt(ka.mw / 1000, 1)} GW · Score ≥ ${t.parameter.klassen.A}`, KCOL.A],
      ["Klasse A + B", ka.n + kb.n, `${fmt((ka.mw + kb.mw) / 1000, 1)} GW · Score ≥ ${t.parameter.klassen.B}`, KCOL.B],
      ["≤ 3 km zur Autobahn-AS", k3.n, `${fmt(k3.mw / 1000, 1)} GW · davon ≤ 1 km: ${fmt(t.korridor["1"].n)}`, "#f2f6fb"],
    ];
    $("#kpis").innerHTML = tiles.map(([l, v, s, c], i) =>
      `<div class="kpi" style="--kc:${c};animation-delay:${0.55 + i * 0.12}s"><div class="k-label">${l}</div><div class="k-val" data-v="${v}">0</div><div class="k-sub">${s}</div></div>`).join("");
    document.querySelectorAll(".kpi .k-val").forEach((el, i) => setTimeout(() => countUp(el, +el.dataset.v, 0, "", 1800), 600 + i * 120));
  }

  // ------------------------------------------------------------ Filter
  function filtersUI() {
    $("#f-klasse").innerHTML = KL.map((k) =>
      `<button type="button" class="chip" data-k="${k}" aria-pressed="true"><span class="sw" style="background:${KCOL[k]}"></span>${k}</button>`).join("");
    $("#f-klasse").addEventListener("click", (e) => {
      const b = e.target.closest(".chip"); if (!b) return;
      const k = b.dataset.k;
      state.kl.has(k) ? state.kl.delete(k) : state.kl.add(k);
      b.setAttribute("aria-pressed", state.kl.has(k));
      update();
    });
    const lands = [...new Set(SITES.map((s) => s.land))].filter(Boolean).sort((a, b) => a.localeCompare(b, "de"));
    $("#f-land").insertAdjacentHTML("beforeend", lands.map((l) => `<option>${esc(l)}</option>`).join(""));
    const bind = (id, key, ev = "change", conv = (v) => v) =>
      $(id).addEventListener(ev, (e) => { state[key] = conv(e.target.value); labels(); update(); });
    bind("#f-typ", "typ"); bind("#f-status", "status"); bind("#f-land", "land");
    bind("#f-mw", "mw", "input", Number); bind("#f-as", "as", "input", Number);
    let tq; $("#f-q").addEventListener("input", (e) => { clearTimeout(tq); tq = setTimeout(() => { state.q = e.target.value.trim().toLowerCase(); update(); }, 200); });
    $("#f-reset").addEventListener("click", () => {
      Object.assign(state, { kl: new Set(KL), typ: "", status: "", land: "", mw: 4, as: 21, q: "" });
      ["#f-typ", "#f-status", "#f-land", "#f-q"].forEach((s) => ($(s).value = ""));
      $("#f-mw").value = 4; $("#f-as").value = 21;
      document.querySelectorAll("#f-klasse .chip").forEach((b) => b.setAttribute("aria-pressed", "true"));
      labels(); update();
    });
    document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
      metric = b.dataset.metric;
      document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
      charts();
    }));
    document.querySelectorAll("#tbl th").forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.k;
      if (sortKey === k) sortAsc = !sortAsc; else { sortKey = k; sortAsc = ["id", "name", "land", "klasse", "typ", "spannung", "d_as", "d_b", "d_ind"].includes(k); }
      table();
    }));
    $("#tbl-more").addEventListener("click", () => { shown += 100; table(); });
    $("#dl-csv").addEventListener("click", downloadCsv);
    labels();
  }

  function labels() {
    $("#v-mw").textContent = state.mw;
    $("#v-as").textContent = state.as > 20 ? "alle" : state.as + " km";
  }

  function pass(s) {
    if (!state.kl.has(s.klasse)) return false;
    if (state.typ && s.typ !== state.typ) return false;
    if (state.status === "betrieb" && s.betrieb < s.mw - 0.001) return false;
    if (state.status === "planung" && s.betrieb >= s.mw - 0.001) return false;
    if (state.land && s.land !== state.land) return false;
    if (s.mw < state.mw) return false;
    if (state.as <= 20 && !(s.d_as <= state.as)) return false;
    if (state.q && !s._q.includes(state.q)) return false;
    return true;
  }

  function update() {
    FILT = SITES.filter(pass);
    shown = 100;
    drawSites();
    charts();
    table();
    topGrid();
    const mw = FILT.reduce((a, s) => a + s.mw, 0);
    $("#map-sub").textContent = `${fmt(FILT.length)} von ${fmt(SITES.length)} Standorten · ${fmt(mw / 1000, 1)} GW`;
  }

  // ------------------------------------------------------------ Top-Standorte
  function topGrid() {
    const top = FILT.filter((s) => s.klasse === "A").sort((a, b) => a.id - b.id).slice(0, 12);
    const el = $("#topgrid");
    el.innerHTML = top.length ? top.map((s, i) => `<button type="button" class="tc" data-id="${s.id}" style="transition-delay:${i * 60}ms">
      ${ring(s.score)}<span class="rank">#${s.id}</span>
      <b>${esc(s.name)}</b>
      <span class="l2">${TYP[s.typ]} · ${fmt(s.mw, 0)} MW · ${esc(s.kreis || s.land)}</span>
      <span class="l3">${km(s.d_as)} zur AS ${esc(s.as.replace(/^\d+[a-z]?\s*/, ""))}</span></button>`).join("")
      : `<p class="note">Keine Standorte der Klasse A in der aktuellen Auswahl.</p>`;
    el.onclick = (e) => { const b = e.target.closest(".tc"); if (b) focusSite(SITES[Number(b.dataset.id) - 1]); };
  }

  function focusSite(s) {
    if (pending) { introDone = true; pending.forEach((m) => m.addTo(siteLayer)); pending = null; }
    $("#map").scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "end" });
    setTimeout(() => {
      map.flyTo([s.lat, s.lon], 12, { duration: REDUCED ? 0 : 1.6 });
      map.once("moveend", () => siteLayer.eachLayer((m) => { if (m._site === s) m.openPopup(); }));
    }, REDUCED ? 0 : 450);
  }

  // ------------------------------------------------------------ Hero-Hintergrund: Deutschland aus Lichtpunkten
  function heroFx() {
    const cv = $("#heroFx"); if (!cv) return;
    const ctx = cv.getContext("2d"), hero = cv.parentElement;
    let W, H, pts, visible = true;
    const size = () => {
      const dpr = Math.min(2, devicePixelRatio || 1);
      W = hero.clientWidth; H = hero.clientHeight; cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // Deutschland rechts im Hero, Höhe ~ 95 % des Heros
      const h = H * 0.95, sc = h / 8.3, cx = W > 900 ? W * 0.76 : W * 0.5;
      const k = Math.cos(51 * Math.PI / 180);
      pts = SITES.map((s) => ({ x: cx + (s.lon - 10.4) * sc * k, y: H * 0.5 - (s.lat - 51.2) * sc, a: s.klasse === "A",
        r: s.klasse === "A" ? 1.6 : 0.9, c: KCOL[s.klasse], ph: Math.random() * 6.28, t: Math.random() }));
    };
    size(); addEventListener("resize", size);
    new IntersectionObserver((es) => { visible = es[0].isIntersecting; }).observe(hero);
    const t0 = performance.now();
    const frame = (now) => {
      requestAnimationFrame(frame);
      if (!visible) return;
      const T = (now - t0) / 1000;
      ctx.clearRect(0, 0, W, H);
      for (const p of pts) {
        const k = REDUCED ? 1 : Math.min(1, Math.max(0, (T - p.t * 1.6) / 0.6));
        if (k <= 0) continue;
        const tw = p.a ? 0.55 + 0.45 * Math.sin(T * 2 + p.ph) : 0.5;
        ctx.globalAlpha = k * tw * (W > 900 ? 0.85 : 0.35);
        ctx.fillStyle = p.c;
        ctx.beginPath(); ctx.arc(p.x, p.y, p.r * (p.a ? 1 + 0.3 * Math.sin(T * 2 + p.ph) : 1), 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 1;
    };
    requestAnimationFrame(frame);
  }

  // ------------------------------------------------------------ Legenden
  function legends() {
    const k = KL.map((x) => `<span class="it"><span class="sw" style="background:${KCOL[x]}"></span>Klasse ${x}</span>`).join("");
    document.querySelectorAll(".legend-k").forEach((el) => (el.innerHTML = k));
    $("#legend-map").innerHTML = k + Object.values(LAYER_STYLE).map((l) =>
      `<span class="it"><span class="sq" style="background:${l.color}"></span>${l.label} (Ebene)</span>`).join("");
  }

  // ------------------------------------------------------------ Karte
  function initMap() {
    map = L.map("map", { preferCanvas: true, zoomSnap: 0.5, minZoom: 5, maxZoom: 17 }).setView([51.2, 10.4], 6);
    // Eingebettete Vektor-Grundkarte (OSM-Auszug, statische Datei) unter den Standorten
    map.createPane("base").style.zIndex = 250;
    const lp = map.createPane("labels"); lp.style.zIndex = 450; lp.style.pointerEvents = "none";
    const vec = { pane: "base", interactive: false, renderer: L.canvas({ pane: "base" }) };
    // Kacheln der deutschen OSM-Community (deutsche Beschriftung), ohne API-Schlüssel
    const tiles = L.tileLayer("https://tile.openstreetmap.de/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
    });
    const none = L.layerGroup();
    none.getAttribution = () => '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende (eingebettete Grundkarte)';
    const baseLayers = { "Eingebettete Grundkarte (offline)": none, "OpenStreetMap-Kacheln (online)": tiles };
    const vecOverlays = {};
    if (BASE) {
      const lines = (arr, st) => L.polyline(arr, { ...vec, ...st });
      const grenze = lines(BASE.grenze, { color: "#3f5274", weight: 1.2, dashArray: "3 4" });
      const bstr = lines(BASE.bstrasse, { color: "#1d2c48", weight: 1 });
      const babGlow = lines(BASE.autobahn, { color: "#6aabf1", weight: 6, opacity: 0.12 });
      const babCore = lines(BASE.autobahn, { color: "#dbe9fb", weight: 1.4, opacity: 0.75 });
      const bab = L.layerGroup([babGlow, babCore]);
      const orte = L.layerGroup();
      const drawOrte = () => {
        orte.clearLayers();
        const z = map.getZoom(), minEw = z < 7 ? 500000 : z < 8 ? 200000 : z < 9 ? 100000 : 0;
        BASE.orte.filter((o) => o[3] >= minEw).forEach((o) => L.marker([o[0], o[1]], {
          pane: "labels", interactive: false, keyboard: false,
          icon: L.divIcon({ className: "ort", html: `<span>${esc(o[2])}</span>`, iconSize: null }),
        }).addTo(orte));
      };
      map.on("zoomend", drawOrte); drawOrte();
      [grenze, bstr, bab, orte].forEach((l) => l.addTo(map));
      Object.assign(vecOverlays, { "Ländergrenzen": grenze, "Autobahnen": bab, "Bundesstraßen": bstr, "Großstädte": orte });
      none.addTo(map);
      $("#map").classList.add("vector");
    } else {
      tiles.addTo(map);
    }
    map.on("baselayerchange", (e) => $("#map").classList.toggle("vector", e.layer === none));
    baseCtl = { baseLayers, vecOverlays };
    map.createPane("sites").style.zIndex = 420;
    siteRenderer = L.canvas({ pane: "sites", padding: 0.3 });
    siteLayer = L.layerGroup().addTo(map);
    const overlays = {};
    for (const [key, st] of Object.entries(LAYER_STYLE)) {
      const g = L.layerGroup();
      (LAYERS[key] || []).forEach((p) => {
        const r = key === "industrie" ? Math.max(3, Math.min(9, Math.sqrt(p[3]) / 2.5)) : 3;
        L.circleMarker([p[0], p[1]], { radius: r, color: "#070b14", weight: 1, fillColor: st.color, fillOpacity: key === "industrie" ? 0.55 : 0.9 })
          .bindTooltip(`${st.label}${p[2] ? ": " + esc(p[2]) : ""}${key === "industrie" ? ` (${fmt(p[3])} ha)` : ""}`)
          .addTo(g);
      });
      overlays[`<span style="color:${st.color}">■</span> ${st.label} (${fmt((LAYERS[key] || []).length)})`] = g;
    }
    L.control.layers(BASE ? baseCtl.baseLayers : null, { ...baseCtl.vecOverlays, ...overlays }, { collapsed: true }).addTo(map);
    L.control.scale({ imperial: false }).addTo(map);
  }

  function drawSites() {
    siteLayer.clearLayers();
    if (asLine) { map.removeLayer(asLine); asLine = null; }
    const order = [...FILT].sort((a, b) => KL.indexOf(b.klasse) - KL.indexOf(a.klasse) || b.mw - a.mw);
    const make = (s) => {
      const m = L.circleMarker([s.lat, s.lon], {
        renderer: siteRenderer, pane: "sites",
        radius: Math.max(2.5, Math.min(14, Math.sqrt(s.mw) * 0.75)),
        color: "#070b14", weight: 0.8, fillColor: KCOL[s.klasse], fillOpacity: s.klasse === "A" ? 0.95 : 0.85,
      });
      m._site = s;
      m.bindTooltip(`${esc(s.name)} · Klasse ${s.klasse} · ${fmt(s.mw, 1)} MW`);
      m.bindPopup(() => popup(s), { maxWidth: 360 });
      m.on("popupopen", () => showAsLine(s));
      return m;
    };
    if (introDone || REDUCED) { order.forEach((s) => make(s).addTo(siteLayer)); return; }
    pending = order.map(make);
  }
  let pending = null;

  // Erster Auftritt der Karte: Hineinfliegen, dann Standorte von Klasse D bis A nacheinander
  function mapIntro() {
    if (introDone) return;
    introDone = true;
    if (!pending) return;
    const list = pending; pending = null;
    map.setView([51.2, 10.4], 5, { animate: false });
    map.flyTo([51.2, 10.4], 6, { duration: 1.8 });
    let i = 0;
    const per = Math.ceil(list.length / 60);
    const step = () => {
      for (let n = 0; n < per && i < list.length; n++, i++) list[i].addTo(siteLayer);
      if (i < list.length) requestAnimationFrame(step);
    };
    setTimeout(() => requestAnimationFrame(step), 300);
  }

  function showAsLine(s) {
    if (asLine) map.removeLayer(asLine);
    if (!s.as_ll) return;
    // Linie vom Leistungsschwerpunkt (Grundlage der Bewertung); bei ausgedehnten Parks
    // zusätzlich der Umkreis der Anlagen und die nächstgelegene Anlage
    asLine = L.layerGroup([
      L.polyline([[s.lat, s.lon], s.as_ll], { color: "#6aabf1", weight: 7, opacity: 0.25, interactive: false }),
      L.polyline([[s.lat, s.lon], s.as_ll], { color: "#f2f6fb", weight: 2, dashArray: "6 6", interactive: false }),
      L.circleMarker(s.as_ll, { radius: 5, color: "#070b14", weight: 1.5, fillColor: "#f2f6fb", fillOpacity: 1, interactive: false }),
    ]).addTo(map);
    if (s.ext > 0.3) {
      L.circle([s.lat, s.lon], { radius: s.ext * 1000, color: "#8fb4e0", weight: 1, fill: false, dashArray: "2 4", interactive: false }).addTo(asLine);
      if (s.min_ll) L.circleMarker(s.min_ll, { radius: 4, color: "#8fb4e0", weight: 1.5, fillColor: "#070b14", fillOpacity: 1, interactive: false })
        .bindTooltip("nächste Anlage des Parks").addTo(asLine);
    }
  }

  function sbar(v) { return `<span class="sbar"><i style="--w:${Math.round(v * 100)}%"></i></span> ${fmt(v, 2)}`; }

  function popup(s) {
    const mix = [["Wind", s.wind], ["PV", s.pv], ["Speicher", s.bess], ["Weitere EE", s.other]]
      .filter((x) => x[1] > 0).map((x) => `${x[0]} ${fmt(x[1], 1)}`).join(" · ");
    const plan = s.mw - s.betrieb;
    return `<div class="pop">
      <div class="ph"><div><h4>${esc(s.name)}</h4>
      <div class="muted">${esc(s.gemeinde)}, ${esc(s.kreis)} (${esc(s.land)})</div></div>${ring(s.score, 52)}</div>
      <p><span class="badge"><span class="sw" style="background:${KCOL[s.klasse]}"></span>Klasse ${s.klasse}</span>
        · Score <b>${fmt(s.score, 1)}</b> · Rang ${fmt(s.id)}</p>
      <table>
        <tr><td>Leistung</td><td><b>${fmt(s.mw, 1)} MW</b> (${mix} MW)${s.kwh ? `<br>Speicher ${fmt(s.kwh / 1000, 1)} MWh` : ""}</td></tr>
        <tr><td>Status</td><td>${plan > 0.01 ? `${fmt(s.betrieb, 1)} MW in Betrieb, ${fmt(plan, 1)} MW in Planung` : "in Betrieb"} · ${s.n} Einheit${s.n > 1 ? "en" : ""}</td></tr>
        <tr><td>Betreiber</td><td>${esc(s.betreiber) || "–"}</td></tr>
        <tr><td>Netz</td><td>${esc(s.spannung)} · ${esc(s.vnb) || "–"}</td></tr>
        <tr><td>Autobahn-AS</td><td><b>${km(s.d_as)}</b> ${esc(s.as)}${s.ext > 0.3 && s.d_as_min != null && s.d_as - s.d_as_min > 0.2
          ? `<br><span class="muted">nächste Anlage des Parks: ${km(s.d_as_min)}</span>` : ""}</td></tr>
        ${s.ext > 0.3 ? `<tr><td>Ausdehnung</td><td>Anlagen bis ${km(s.ext)} um das Zentrum</td></tr>` : ""}
        <tr><td>Kraftfahrstr.</td><td>${km(s.d_kfs)} ${esc(s.kfs)}</td></tr>
        <tr><td>B-Knoten</td><td>${km(s.d_b)}</td></tr>
        <tr><td>Industrie</td><td>${km(s.d_ind)} ${esc(s.ind)}${s.ind_ha ? ` (${fmt(s.ind_ha)} ha)` : ""}</td></tr>
        <tr><td>Rastanlage</td><td>${km(s.d_rast)} ${esc(s.rast)}</td></tr>
        <tr><td>Verkehr</td><td>${sbar(s.s_v)}</td></tr>
        <tr><td>Industrie</td><td>${sbar(s.s_i)}</td></tr>
        <tr><td>Leistung</td><td>${sbar(s.s_l)}</td></tr>
        <tr><td>Hybrid</td><td>${sbar(s.s_h)}</td></tr>
      </table>
      <div class="muted">Größte Einheit: ${esc(s.mastr)}</div>
    </div>`;
  }

  // ------------------------------------------------------------ Diagramme
  const tip = $("#tip");
  function tipOn(e, html) { tip.innerHTML = html; tip.hidden = false; tipMove(e); }
  function tipMove(e) {
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + w > innerWidth - 8) x = e.clientX - w - 14;
    if (y + h > innerHeight - 8) y = e.clientY - h - 14;
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  function tipOff() { tip.hidden = true; }
  document.addEventListener("mousemove", (e) => { if (!tip.hidden) tipMove(e); });

  function group(key, labelFn) {
    const g = new Map();
    for (const s of FILT) {
      const k = s[key];
      if (!g.has(k)) g.set(k, { label: labelFn ? labelFn(k) : (k || "ohne Angabe"), A: 0, B: 0, C: 0, D: 0, nA: 0, nB: 0, nC: 0, nD: 0 });
      const o = g.get(k);
      o[s.klasse] += metric === "n" ? 1 : s.mw;
      o["n" + s.klasse] += 1;
    }
    return [...g.values()].map((o) => ({ ...o, tot: KL.reduce((a, k) => a + o[k], 0) })).sort((a, b) => b.tot - a.tot);
  }

  function hbars(el, rows, unit) {
    const max = Math.max(1, ...rows.map((r) => r.tot));
    el.innerHTML = rows.length ? rows.map((r, i) => `
      <span class="lab">${esc(r.label)}</span>
      <div class="track">${KL.filter((k) => r[k] > 0).map((k) =>
        `<div class="seg-bar" data-i="${i}" data-k="${k}" style="width:${(r[k] / max) * 100}%;background:${KCOL[k]}"></div>`).join("")}</div>
      <span class="tot">${fmt(r.tot, 0)}</span>`).join("") : `<span class="lab">Keine Standorte in der Auswahl</span>`;
    el.onmouseover = (e) => {
      const b = e.target.closest(".seg-bar"); if (!b) return;
      const r = rows[b.dataset.i], k = b.dataset.k;
      tipOn(e, `<div>${esc(r.label)} · Klasse ${k}</div><b>${fmt(r[k], 0)} ${unit}</b> von ${fmt(r.tot, 0)} (${fmt((r[k] / r.tot) * 100, 0)} %)`);
    };
    el.onmouseout = (e) => { if (e.target.closest(".seg-bar")) tipOff(); };
  }

  function charts() {
    const unit = metric === "n" ? "Standorte" : "MW";
    hbars($("#ch-land"), group("land"), unit);
    hbars($("#ch-typ"), group("typ", (k) => TYP[k] || k), unit);

    // Histogramm Distanz AS
    const edges = [0, 1, 2, 3, 5, 10, 20, Infinity];
    const labs = SUM.hist_labels;
    const bins = labs.map((l) => ({ label: l, A: 0, B: 0, C: 0, D: 0 }));
    for (const s of FILT) {
      if (s.d_as == null) continue;
      const j = edges.findIndex((e, i) => s.d_as >= e && s.d_as < edges[i + 1]);
      if (j >= 0) bins[j][s.klasse] += metric === "n" ? 1 : s.mw;
    }
    bins.forEach((b) => (b.tot = KL.reduce((a, k) => a + b[k], 0)));
    const max = Math.max(1, ...bins.map((b) => b.tot));
    const el = $("#ch-as");
    el.innerHTML = bins.map((b, i) => `<div class="vcol">${KL.filter((k) => b[k] > 0).map((k) =>
      `<div class="seg-bar" data-i="${i}" data-k="${k}" style="height:${(b[k] / max) * 88}%;background:${KCOL[k]}"></div>`).join("")}
      <span class="vtot" style="bottom:${(b.tot / max) * 88 + 2}%">${fmt(b.tot, 0)}</span></div>`).join("");
    el.nextElementSibling?.classList.contains("vlabels") && el.nextElementSibling.remove();
    el.insertAdjacentHTML("afterend", `<div class="vlabels">${labs.map((l) => `<span>${l}</span>`).join("")}</div>`);
    el.onmouseover = (e) => {
      const s = e.target.closest(".seg-bar"); if (!s) return;
      const b = bins[s.dataset.i], k = s.dataset.k;
      tipOn(e, `<div>${b.label} km · Klasse ${k}</div><b>${fmt(b[k], 0)} ${unit}</b> von ${fmt(b.tot, 0)}`);
    };
    el.onmouseout = (e) => { if (e.target.closest(".seg-bar")) tipOff(); };
  }

  // ------------------------------------------------------------ Tabelle
  function sorted() {
    const k = sortKey, dir = sortAsc ? 1 : -1;
    return [...FILT].sort((a, b) => {
      const x = a[k], y = b[k];
      if (x == null || y == null) return (x == null) - (y == null);
      return (typeof x === "string" ? x.localeCompare(y, "de") : x - y) * dir;
    });
  }

  function table() {
    const rows = sorted();
    document.querySelectorAll("#tbl th").forEach((th) => {
      th.classList.toggle("sorted", th.dataset.k === sortKey);
      th.classList.toggle("asc", th.dataset.k === sortKey && sortAsc);
    });
    $("#tbl tbody").innerHTML = rows.slice(0, shown).map((s) => `<tr data-id="${s.id}">
      <td class="num">${s.id}</td>
      <td><span class="badge"><span class="sw" style="background:${KCOL[s.klasse]}"></span>${s.klasse}</span></td>
      <td class="num">${fmt(s.score, 1)}</td>
      <td>${esc(s.name)}<span class="s2">${esc(s.betreiber)}</span></td>
      <td>${TYP[s.typ]}${s.betrieb < s.mw - 0.001 ? '<span class="s2">mit Planung</span>' : ""}</td>
      <td class="num">${fmt(s.mw, 1)}</td>
      <td>${esc(s.land)}<span class="s2">${esc(s.kreis)}</span></td>
      <td class="num">${km(s.d_as)}<span class="s2">${esc(s.as)}</span></td>
      <td class="num">${km(s.d_b)}</td>
      <td class="num">${km(s.d_ind)}</td>
      <td>${esc(s.spannung)}</td></tr>`).join("");
    $("#tbl-sub").textContent = `${fmt(Math.min(shown, rows.length))} von ${fmt(rows.length)} Standorten angezeigt. Ein Klick auf eine Zeile zeigt den Standort auf der Karte.`;
    $("#tbl-more").hidden = shown >= rows.length;
    $("#tbl tbody").onclick = (e) => {
      const tr = e.target.closest("tr"); if (!tr) return;
      focusSite(SITES[Number(tr.dataset.id) - 1]);
    };
  }

  function downloadCsv() {
    const cols = ["id", "klasse", "score", "name", "typ", "mw", "wind", "pv", "bess", "other", "kwh", "betrieb", "n", "lat", "lon",
      "land", "kreis", "gemeinde", "betreiber", "vnb", "spannung", "mastr", "d_as", "as", "d_kfs", "kfs", "d_b", "d_ind", "ind", "ind_ha", "d_rast", "rast"];
    const q = (v) => (typeof v === "number" ? String(v).replace(".", ",") : `"${String(v ?? "").replace(/"/g, '""')}"`);
    const csv = "﻿" + cols.join(";") + "\n" + sorted().map((s) => cols.map((c) => q(s[c])).join(";")).join("\n");
    const a = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" })), download: "colocation_standorte_auswahl.csv",
    });
    a.click(); URL.revokeObjectURL(a.href);
  }

  // ------------------------------------------------------------ Methodik
  function methodik() {
    const f = SUM.funnel, p = SUM.parameter;
    $("#p-radius").textContent = p.cluster_radius_m;
    const pct = (w) => fmt(w * 100) + " %";
    $("#w-v").textContent = pct(p.gewichte.verkehr); $("#w-i").textContent = pct(p.gewichte.industrie);
    $("#w-l").textContent = pct(p.gewichte.leistung); $("#w-h").textContent = pct(p.gewichte.hybrid);
    const k = p.klassen;
    $("#klassen-def").innerHTML = `Klassen: <b>A</b> ab ${k.A} Punkten, <b>B</b> ab ${k.B}, <b>C</b> ab ${k.C}, <b>D</b> darunter.`;
    const rows = [
      ["MaStR-Einheiten im Auszug (≥ 4 MW)", f.gesamt, ""],
      ["stillgelegt", -(f.x_status || 0), "neg"],
      ["Offshore-Wind", -(f.x_offshore || 0), "neg"],
      ["konventionell (Gas, Kohle, Öl, Kernenergie, Abfall u. a.)", -(f.x_konventionell || 0), "neg"],
      ["Pumpspeicher", -(f.x_pumpspeicher || 0), "neg"],
      ["ohne gültige Koordinate", -(f.x_koordinate || 0), "neg"],
      ["Geeignete Einheiten", f.geeignet, "res"],
      [`zusammengefasst zu Standorten`, SUM.n_sites, "res"],
    ];
    $("#funnel").innerHTML = `<div class="funnel">${rows.map(([l, v, c]) =>
      `<span class="${c}">${l}</span><span class="num ${c}">${v < 0 ? "− " + fmt(-v) : fmt(v)}</span>`).join("")}</div>`;
  }
})();
