/**
 * print.js - Onglet Impression : etiquettes produits et QR d'armoires.
 *
 * Tout le rendu se fait ici, en HTML dimensionne en mm, puis window.print() :
 * n'importe quelle imprimante (laser + planche A4 ou rouleau 50x25), aucun moteur PDF.
 * Le serveur ne fournit que les donnees (api/search, api/inventory, api/locations)
 * et les QR en SVG (api/qr.svg).
 */

// Formats : dimensions en mm. Une planche A4 sans marge (3x8 de 70x37, 2x4 de 105x74)
// correspond aux planches courantes ; « Decalage X/Y » rattrape le calage de l'imprimante.
const FORMATS = {
  small: { name: "Petit flacon 50×25 mm (rouleau)", pageW: 50, pageH: 25, w: 50, h: 25, cols: 1, rows: 1 },
  medium: { name: "Moyen 70×37 mm (planche A4 3×8)", pageW: 210, pageH: 297, w: 70, h: 37, cols: 3, rows: 8 },
  large: { name: "Grand 105×74 mm (planche A4 2×4)", pageW: 210, pageH: 297, w: 105, h: 74.25, cols: 2, rows: 4 },
};

// Le reglement CLP limite a 6 les conseils de prudence sur l'etiquette.
const MAX_P = 6;

// Mention d'avertissement deduite des codes H, quand `signal_words` est vide (le cas
// le plus frequent en base). Les codes dont la mention depend de la categorie (H228,
// H242, H261, H272 : Danger en cat. 1, Attention ensuite) sont classes Danger : sur une
// etiquette, sur-avertir vaut mieux que sous-avertir.
const DANGER_H = new Set([
  200, 201, 202, 203, 205, 206, 207, 220, 222, 224, 225, 228, 230, 231, 232, 240, 241,
  242, 250, 251, 260, 261, 270, 271, 272, 300, 301, 304, 310, 311, 314, 318, 330, 331,
  334, 340, 350, 360, 370, 372,
]);
const WARNING_H = new Set([
  204, 208, 221, 223, 226, 227, 229, 252, 280, 281, 290, 302, 305, 312, 315, 317, 319,
  332, 335, 336, 341, 351, 361, 371, 373, 400, 410, 420,
]);

const state = {
  tab: "labels",
  format: { labels: "medium", qr: "large" },
  basket: new Map(), // rowid -> row
  results: [],
  locations: [],
  checkedLocs: new Set(),
  qrBase: "",
  hMap: {},
  pMap: {},
};

const $ = (id) => document.getElementById(id);

function debounce(fn, delay) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), delay);
  };
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

// ---------------------------------------------------------------------------
// Donnees
// ---------------------------------------------------------------------------

function splitCodes(raw) {
  return (raw || "")
    .split(/[,;|]/)
    .map((t) => t.replace(/\s+/g, "").toUpperCase())
    .filter(Boolean);
}

function parsePictograms(raw) {
  return splitCodes(raw)
    .map((t) => {
      const m = t.match(/GHS0*([0-9]{1,2})/);
      return m ? `GHS${m[1].padStart(2, "0")}` : null;
    })
    .filter((t, i, all) => t && all.indexOf(t) === i);
}

function firstCas(raw) {
  const m = (raw || "").match(/\b\d{2,7}-\d{2}-\d\b/);
  return m ? m[0] : "";
}

function productName(row) {
  return (row.product_name_complete || row.chemical_name || "(sans nom)").trim();
}

// Les phrases officielles contiennent des trous a remplir ('<indiquer la voie
// d'exposition...>') : sans information pour les completer, on les retire.
function statementText(code, map) {
  return rawStatementText(code, map).replace(/\s*<[^>]*>/g, "").replace(/\s+([.,;])/g, "$1");
}

function rawStatementText(code, map) {
  if (map[code]) return map[code];
  // Combinaisons 'H302+H312' absentes du referentiel : on recolle les textes unitaires.
  if (code.includes("+")) {
    const parts = code.split("+").map((c) => map[c]);
    if (parts.every(Boolean)) return parts.join(" ");
  }
  if (code.endsWith("I") && map[`${code.slice(0, -1)}i`]) return map[`${code.slice(0, -1)}i`];
  return "";
}

function signalWord(row) {
  const raw = (row.signal_words || "").toLowerCase();
  if (raw.includes("danger")) return "Danger";
  if (raw.includes("attention") || raw.includes("warning")) return "Attention";
  let word = "";
  splitCodes(row.hazard_statements).forEach((code) => {
    const m = code.match(/^H(\d{3})/);
    if (!m) return;
    const n = Number(m[1]);
    if (DANGER_H.has(n)) word = "Danger";
    else if (WARNING_H.has(n) && !word) word = "Attention";
  });
  return word;
}

// Meme regle que sds_url dans app/routes/search.py : api/inventory/<id> ne la calcule pas.
function sdsUrl(row) {
  if (row.sds_url !== undefined) return row.sds_url;
  const p = row.sds_path || "";
  if (!p) return "";
  if (/^[A-Za-z]:[\\/]/.test(p) || p.startsWith("/")) return `sds/${p.split(/[\\/]/).pop()}`;
  return `sds/${p.replace(/\\/g, "/").replace(/^\/+/, "")}`;
}

// Le QR d'un flacon mene a sa FDS (nommee par CAS : le lien survit a une mise a jour
// de la FDS) ; sans FDS, a l'inventaire filtre sur son CAS ou son nom.
function productQrTarget(row) {
  const sds = sdsUrl(row);
  if (sds) return state.qrBase + sds;
  return `${state.qrBase}?q=${encodeURIComponent(firstCas(row.cas_numbers) || productName(row))}`;
}

function locQrTarget(loc) {
  return `${state.qrBase}?loc=${encodeURIComponent(loc.id)}`;
}

function qrImg(target) {
  const img = el("img");
  img.alt = "QR";
  img.src = `api/qr.svg?data=${encodeURIComponent(target)}`;
  return img;
}

async function loadStatementMaps() {
  const [h, p, o] = await Promise.all(
    ["data/h_statements.json", "data/p_statements.json", "data/hp_overrides.json"].map((u) =>
      fetch(u).then((r) => r.json()).catch(() => ({}))
    )
  );
  const norm = (obj) =>
    Object.fromEntries(Object.entries(obj || {}).map(([k, v]) => [k.replace(/\s+/g, "").toUpperCase(), v]));
  state.hMap = norm(h);
  state.pMap = norm(p);
  // hp_overrides est en anglais : il ne comble que les codes absents du referentiel FR.
  Object.entries(norm(o)).forEach(([k, v]) => {
    const target = k.startsWith("P") ? state.pMap : state.hMap;
    if (!target[k]) target[k] = v;
  });
}

// ---------------------------------------------------------------------------
// Etiquettes
// ---------------------------------------------------------------------------

function buildProductLabel(row, fmtKey) {
  const label = el("div", `label fmt-${fmtKey}`);

  const head = el("div", "lbl-head");
  head.appendChild(el("div", "lbl-name", productName(row)));
  const metaLine = el("div", "lbl-meta");
  const cas = firstCas(row.cas_numbers);
  if (cas) metaLine.appendChild(document.createTextNode(`CAS ${cas}`));
  const signal = signalWord(row);
  if (signal) {
    if (cas) metaLine.appendChild(document.createTextNode(" · "));
    metaLine.appendChild(el("span", "lbl-signal", signal));
  }
  head.appendChild(metaLine);
  label.appendChild(head);

  const pictos = parsePictograms(row.pictograms);
  // many : le petit format passe a 8 mm des 4 pictos ; lots : le moyen des 5.
  const pictoBox = el("div", "lbl-pictos");
  pictoBox.classList.toggle("many", pictos.length > 3);
  pictoBox.classList.toggle("lots", pictos.length > 4);
  pictos.forEach((code) => {
    const img = el("img");
    img.src = `pictograms/${code}.svg`;
    img.alt = code;
    pictoBox.appendChild(img);
  });
  label.appendChild(pictoBox);

  const qr = el("div", "lbl-qr");
  qr.appendChild(qrImg(productQrTarget(row)));
  label.appendChild(qr);

  const hCodes = splitCodes(row.hazard_statements);
  const pCodes = splitCodes(row.precautionary_statements).slice(0, MAX_P);
  const text = el("div", "lbl-text");
  text.appendChild(el("div", "lbl-codes", hCodes.join(", ")));
  const hBox = el("div", "lbl-h");
  hCodes.forEach((code) => {
    const line = el("div");
    line.appendChild(el("span", "stmt-code", code));
    const t = statementText(code, state.hMap);
    if (t) line.appendChild(document.createTextNode(` ${t}`));
    hBox.appendChild(line);
  });
  text.appendChild(hBox);
  const pBox = el("div", "lbl-p");
  pCodes.forEach((code) => {
    const line = el("div");
    line.appendChild(el("span", "stmt-code", code));
    const t = statementText(code, state.pMap);
    if (t) line.appendChild(document.createTextNode(` ${t}`));
    pBox.appendChild(line);
  });
  text.appendChild(pBox);
  label.appendChild(text);

  const foot = el("div", "lbl-foot");
  foot.appendChild(el("span", "", row.place || ""));
  foot.appendChild(
    el("span", "", `Étiquette interne · FDS via QR · ${new Date().toLocaleDateString("fr-BE")}`)
  );
  label.appendChild(foot);
  return label;
}

function buildLocationLabel(loc, fmtKey) {
  const label = el("div", `label lbl-loc ${fmtKey}`);
  const text = el("div", "loc-text");
  text.appendChild(el("div", "loc-kicker", "Inventaire chimique"));
  text.appendChild(el("div", "loc-label", loc.label));
  text.appendChild(el("div", "loc-hint", "Scanner pour voir le contenu (réseau local)"));
  text.appendChild(el("div", "loc-id", loc.id));
  label.appendChild(text);
  const qr = el("div", "lbl-qr");
  qr.appendChild(qrImg(locQrTarget(loc)));
  label.appendChild(qr);
  return label;
}

// Tant que le contenu deborde, on durcit par paliers : police reduite, P masques,
// H en codes seuls, police encore reduite. Mesure a l'ecran : l'apercu a les memes
// dimensions en mm que le papier.
const FIT_LEVELS = ["fit-1", "fit-2", "fit-3", "fit-4"];

function overflows(label) {
  const boxes = [label, ...label.querySelectorAll(".lbl-text, .lbl-head")];
  return boxes.some((b) => b.scrollHeight > b.clientHeight + 1);
}

function fitLabel(label) {
  for (const level of FIT_LEVELS) {
    if (!overflows(label)) return;
    label.classList.add(level);
  }
}

function currentItems() {
  if (state.tab === "labels") {
    return [...state.basket.values()].map((row) => ({ kind: "product", data: row }));
  }
  return state.locations
    .filter((l) => state.checkedLocs.has(l.id))
    .map((loc) => ({ kind: "loc", data: loc }));
}

function render() {
  const fmtKey = state.format[state.tab];
  const fmt = FORMATS[fmtKey];
  const copies = Math.max(1, Math.min(50, parseInt($("opt-copies").value, 10) || 1));
  const perSheet = fmt.cols * fmt.rows;
  const skip = perSheet > 1 ? Math.max(0, parseInt($("opt-skip").value, 10) || 0) % perSheet : 0;
  const dx = parseFloat($("opt-dx").value) || 0;
  const dy = parseFloat($("opt-dy").value) || 0;

  $("page-style").textContent = `@page { size: ${fmt.pageW}mm ${fmt.pageH}mm; margin: 0; }`;

  const items = [];
  currentItems().forEach((item) => {
    for (let i = 0; i < copies; i += 1) items.push(item);
  });

  const preview = $("preview");
  preview.innerHTML = "";
  updateCounts(items.length);
  if (!items.length) return;

  const slots = [...Array(skip).fill(null), ...items];
  const offX = (fmt.pageW - fmt.cols * fmt.w) / 2 + dx;
  const offY = (fmt.pageH - fmt.rows * fmt.h) / 2 + dy;

  for (let start = 0; start < slots.length; start += perSheet) {
    const sheet = el("div", "sheet");
    sheet.style.width = `${fmt.pageW}mm`;
    sheet.style.height = `${fmt.pageH}mm`;
    const grid = el("div", "sheet-grid");
    grid.style.left = `${offX}mm`;
    grid.style.top = `${offY}mm`;
    grid.style.gridTemplateColumns = `repeat(${fmt.cols}, ${fmt.w}mm)`;
    grid.style.gridTemplateRows = `repeat(${fmt.rows}, ${fmt.h}mm)`;

    slots.slice(start, start + perSheet).forEach((item) => {
      let label;
      if (!item) label = el("div", "label blank");
      else if (item.kind === "product") label = buildProductLabel(item.data, fmtKey);
      else label = buildLocationLabel(item.data, fmtKey);
      label.style.width = `${fmt.w}mm`;
      label.style.height = `${fmt.h}mm`;
      grid.appendChild(label);
    });
    sheet.appendChild(grid);
    preview.appendChild(sheet);
  }

  requestAnimationFrame(() => preview.querySelectorAll(".label.fmt-small, .label.fmt-medium, .label.fmt-large").forEach(fitLabel));
}

const renderSoon = debounce(render, 80);

function updateCounts(labelCount) {
  const n = state.basket.size;
  $("basket-count").textContent = n ? `(${n} flacon${n > 1 ? "s" : ""})` : "";
  $("btn-print").textContent = labelCount ? `Imprimer (${labelCount})` : "Imprimer";
  $("btn-print").disabled = !labelCount;
}

// ---------------------------------------------------------------------------
// Onglet etiquettes : recherche + panier
// ---------------------------------------------------------------------------

function pictoThumbs(row) {
  const box = el("span", "pick-pictos");
  parsePictograms(row.pictograms).forEach((code) => {
    const img = el("img");
    img.src = `pictograms/${code}.svg`;
    img.alt = code;
    box.appendChild(img);
  });
  return box;
}

function rowItem(row, actionLabel, onAction) {
  const li = el("li");
  const main = el("div", "pick-main");
  main.appendChild(el("div", "pick-name", productName(row)));
  const sub = [firstCas(row.cas_numbers), row.place].filter(Boolean).join(" · ");
  main.appendChild(el("div", "pick-sub", sub));
  li.appendChild(main);
  li.appendChild(pictoThumbs(row));
  const btn = el("button", "btn-small", actionLabel);
  btn.type = "button";
  btn.addEventListener("click", onAction);
  li.appendChild(btn);
  return li;
}

function renderResults() {
  const list = $("lbl-results");
  list.innerHTML = "";
  state.results.forEach((row) => {
    const inBasket = state.basket.has(row.rowid);
    list.appendChild(
      rowItem(row, inBasket ? "✓" : "+", () => {
        if (state.basket.has(row.rowid)) state.basket.delete(row.rowid);
        else state.basket.set(row.rowid, row);
        renderResults();
        renderBasket();
      })
    );
  });
}

function renderBasket() {
  const list = $("basket");
  list.innerHTML = "";
  state.basket.forEach((row) => {
    list.appendChild(
      rowItem(row, "✕", () => {
        state.basket.delete(row.rowid);
        renderResults();
        renderBasket();
      })
    );
  });
  renderSoon();
}

async function searchProducts() {
  const q = $("lbl-search").value.trim();
  const loc = $("lbl-loc").value;
  const info = $("lbl-results-info");
  if (!q && !loc) {
    state.results = [];
    info.textContent = "";
    renderResults();
    return;
  }
  const params = new URLSearchParams({ q, limit: loc ? "1000" : "100", sort: "product_name_complete" });
  if (loc) params.set("loc", loc);
  const data = await (await fetch(`api/search?${params}`)).json();
  state.results = data.rows || [];
  info.textContent = `${state.results.length} / ${data.total || 0} résultat(s)`;
  renderResults();
}

// ?ids=12,34 : arrivee depuis le bouton « Etiquette » de la fiche d'edition.
async function loadIdsFromUrl() {
  const ids = (new URLSearchParams(window.location.search).get("ids") || "")
    .split(",")
    .map((s) => parseInt(s, 10))
    .filter((n) => n > 0);
  for (const id of ids) {
    try {
      const resp = await fetch(`api/inventory/${id}`);
      if (resp.ok) {
        const row = (await resp.json()).row;
        if (row) state.basket.set(row.rowid, row);
      }
    } catch {
      /* ligne supprimee entre-temps : ignoree */
    }
  }
}

// ---------------------------------------------------------------------------
// Onglet QR armoires
// ---------------------------------------------------------------------------

function renderLocations() {
  const filter = $("qr-filter").value.trim().toLowerCase();
  const list = $("qr-list");
  list.innerHTML = "";
  state.locations
    .filter((l) => !filter || l.label.toLowerCase().includes(filter) || l.id.includes(filter))
    .forEach((loc) => {
      const li = el("li");
      const label = el("label");
      const cb = el("input");
      cb.type = "checkbox";
      cb.checked = state.checkedLocs.has(loc.id);
      cb.addEventListener("change", () => {
        if (cb.checked) state.checkedLocs.add(loc.id);
        else state.checkedLocs.delete(loc.id);
        renderSoon();
      });
      label.appendChild(cb);
      const main = el("span", "pick-main");
      main.appendChild(el("span", "pick-name", loc.label));
      main.appendChild(el("span", "pick-sub", `  ${loc.count} flacon${loc.count > 1 ? "s" : ""} · ${loc.id}`));
      label.appendChild(main);
      li.appendChild(label);
      list.appendChild(li);
    });
}

function visibleLocationIds() {
  const filter = $("qr-filter").value.trim().toLowerCase();
  return state.locations
    .filter((l) => !filter || l.label.toLowerCase().includes(filter) || l.id.includes(filter))
    .map((l) => l.id);
}

// ---------------------------------------------------------------------------
// Initialisation
// ---------------------------------------------------------------------------

function setTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".print-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $("tab-labels").classList.toggle("hidden", tab !== "labels");
  $("tab-qr").classList.toggle("hidden", tab !== "qr");
  $("opt-format").value = state.format[tab];
  history.replaceState(null, "", `${window.location.search}${tab === "qr" ? "#qr" : ""}`);
  render();
}

(async function init() {
  const fmtSelect = $("opt-format");
  Object.entries(FORMATS).forEach(([key, fmt]) => {
    const opt = el("option", "", fmt.name);
    opt.value = key;
    fmtSelect.appendChild(opt);
  });

  try {
    const cfg = await (await fetch("api/print-config")).json();
    state.qrBase = cfg.qr_base_url || "";
  } catch {
    state.qrBase = "";
  }
  if (!state.qrBase) state.qrBase = new URL("./", window.location.href).href;
  if (!state.qrBase.endsWith("/")) state.qrBase += "/";
  $("qr-base-info").textContent = `QR → ${state.qrBase}`;

  const [, locData] = await Promise.all([
    loadStatementMaps(),
    fetch("api/locations").then((r) => r.json()).catch(() => ({ locations: [] })),
  ]);
  state.locations = locData.locations || [];
  const locSelect = $("lbl-loc");
  state.locations.forEach((loc) => {
    const opt = el("option", "", `${loc.label} (${loc.count})`);
    opt.value = loc.id;
    locSelect.appendChild(opt);
  });
  renderLocations();

  await loadIdsFromUrl();
  renderBasket();

  document.querySelectorAll(".print-tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
  fmtSelect.addEventListener("change", () => {
    state.format[state.tab] = fmtSelect.value;
    render();
  });
  ["opt-copies", "opt-skip", "opt-dx", "opt-dy"].forEach((id) => $(id).addEventListener("input", renderSoon));
  $("btn-print").addEventListener("click", () => window.print());

  $("lbl-search").addEventListener("input", debounce(searchProducts, 200));
  $("lbl-loc").addEventListener("change", searchProducts);
  $("lbl-add-all").addEventListener("click", () => {
    state.results.forEach((row) => state.basket.set(row.rowid, row));
    renderResults();
    renderBasket();
  });
  $("basket-clear").addEventListener("click", () => {
    state.basket.clear();
    renderResults();
    renderBasket();
  });

  $("qr-filter").addEventListener("input", renderLocations);
  $("qr-all").addEventListener("click", () => {
    visibleLocationIds().forEach((id) => state.checkedLocs.add(id));
    renderLocations();
    renderSoon();
  });
  $("qr-none").addEventListener("click", () => {
    visibleLocationIds().forEach((id) => state.checkedLocs.delete(id));
    renderLocations();
    renderSoon();
  });

  setTab(window.location.hash === "#qr" ? "qr" : "labels");
})();
