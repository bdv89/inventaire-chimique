const state = {
  q: "",
  sort: "",
  dir: "asc",
  limit: 200,
  offset: 0,
  columns: [],
  filters: {}, // colonne -> texte du champ de filtre (ligne sous les en-tetes)
  loc: "", // emplacement normalise (?loc=..., QR colle sur l'armoire)
  locLabel: "",
};

const searchInput = document.getElementById("search");
const thead = document.getElementById("thead");
const tbody = document.getElementById("tbody");
const stats = document.getElementById("stats");
const statsCas = document.getElementById("stats-cas");
const statsRisques = document.getElementById("stats-risques");
const statsSdsCount = document.querySelector("#stats-sds .sds-count");
const meta = document.getElementById("meta");

// Pagination : cibles par CLASSE et jamais par id, avec le meme gestionnaire branche sur
// chaque exemplaire trouve. Ajouter un second pager au-dessus du tableau ne coutera alors
// que du HTML, sans toucher a ce fichier.
const pagerPrevs = document.querySelectorAll(".pager-prev");
const pagerNexts = document.querySelectorAll(".pager-next");
const pagerInfos = document.querySelectorAll(".pager-info");
const pagerSizes = document.querySelectorAll(".pager-size-select");
let H_MAP = {};
let P_MAP = {};

function normalizeStatementCode(code) {
  if (!code) return "";
  const cleaned = code.replace(/\s+/g, "").toUpperCase();
  return cleaned;
}

function debounce(fn, delay) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), delay);
  };
}

const viewColumns = [
  "product_name_complete",
  "cas_numbers",
  "place",
  "mass_volume",
  "pictograms",
  "hazard_statements_text",
  "precautionary_statements_text",
  "reference_person",
  "project_name",
  "hint",
  "storage",
];

const columnLabels = {
  product_name_complete: "Produit / Chimie",
  cas_numbers: "CAS",
  place: "Emplacement",
  mass_volume: "Masse / Volume",
  pictograms: "Pictogrammes",
  hazard_statements_text: "Phrases H",
  precautionary_statements_text: "Phrases P",
  reference_person: "Référent",
  project_name: "Projet",
  hint: "Hint",
  storage: "Storage",
};

// Colonnes toggleables et leur etat par defaut.
// Produit et CAS ne figurent PAS ici : colonnes d'identite toujours visibles.
// Toute colonne presente ici obtient un bouton toggle (genere dans initToggleButtons).
const columnVisibility = {
  place: true,
  mass_volume: true,
  pictograms: true,
  hazard_statements_text: false,
  precautionary_statements_text: false,
  // Masquees par defaut : mesure du 2026-08-02, ces deux colonnes sont vides sur les 2412
  // lignes de la base. Affichees, elles occupaient 240px de largeur pour n'afficher que du
  // vide. Leurs boutons restent la : il suffit d'un clic pour les faire reapparaitre le
  // jour ou elles seront remplies.
  reference_person: false,
  project_name: false,
  hint: false,
  storage: false,
};

// Cle de PRODUCTION, sans suffixe. L'instance experimentale (260304-exp, port 8002) utilise
// "columnVisibility" : les deux applications sont servies par le meme hote derriere
// nginx (/inventory/ et /inventory-exp/) et partagent donc le meme localStorage. Sans cette
// distinction, les essais d'interface modifieraient l'affichage des utilisateurs reels.
const VISIBILITY_KEY = "columnVisibility";

function loadColumnVisibility() {
  const saved = localStorage.getItem(VISIBILITY_KEY);
  if (saved) {
    try {
      Object.assign(columnVisibility, JSON.parse(saved));
    } catch (e) {}
  }
}

function saveColumnVisibility() {
  localStorage.setItem(VISIBILITY_KEY, JSON.stringify(columnVisibility));
}

// --- Bascule compact / hauteur auto -------------------------------------------------------
// Purement CSS (classe .rows-auto sur <body>) : ni requete, ni re-rendu du tableau.
const ROW_HEIGHT_KEY = "rowHeight";

function appliquerHauteur(auto) {
  document.body.classList.toggle("rows-auto", auto);
  const btn = document.getElementById("row-height-btn");
  if (!btn) return;
  btn.classList.toggle("active", auto);
  btn.setAttribute("aria-pressed", auto ? "true" : "false");
  btn.title = auto
    ? "Revenir aux lignes compactes"
    : "Afficher le contenu entier des cellules";
}

function initRowHeight() {
  let auto = false;
  try {
    auto = localStorage.getItem(ROW_HEIGHT_KEY) === "auto";
  } catch (e) {}
  appliquerHauteur(auto);
  const btn = document.getElementById("row-height-btn");
  if (!btn) return;
  btn.addEventListener("click", () => {
    const suivant = !document.body.classList.contains("rows-auto");
    try {
      localStorage.setItem(ROW_HEIGHT_KEY, suivant ? "auto" : "compact");
    } catch (e) {}
    appliquerHauteur(suivant);
  });
}

function parsePictograms(raw) {
  if (!raw) return [];
  const tokens = raw
    .split(/[,;|]/)
    .map((t) => t.trim())
    .filter(Boolean);
  return tokens.map((t) => {
    const m = t.toUpperCase().match(/GHS0*([0-9]{1,2})/);
    if (!m) return t;
    const n = m[1].padStart(2, "0");
    return `GHS${n}`;
  });
}

function renderPictograms(raw) {
  const tokens = parsePictograms(raw);
  const wrap = document.createElement("div");
  wrap.className = "pictos";
  if (!tokens.length) {
    wrap.textContent = "";
    return wrap;
  }
  tokens.forEach((t) => {
    if (t.toUpperCase().startsWith("GHS")) {
      const img = document.createElement("img");
      img.className = "picto-img";
      img.alt = t;
      img.title = t;
      img.src = `pictograms/${t}.svg`;
      img.onerror = () => {
        const fallback = document.createElement("div");
        fallback.className = "picto text";
        fallback.title = t;
        const label = document.createElement("span");
        label.textContent = t;
        fallback.appendChild(label);
        img.replaceWith(fallback);
      };
      wrap.appendChild(img);
    } else {
      const el = document.createElement("div");
      const label = document.createElement("span");
      el.className = "picto text";
      el.title = t;
      label.textContent = t;
      el.appendChild(label);
      wrap.appendChild(el);
    }
  });
  return wrap;
}

function loadStatementMaps() {
  return Promise.all([
    fetch("data/h_statements.json").then((r) => r.json()),
    fetch("data/p_statements.json").then((r) => r.json()),
    fetch("data/hp_overrides.json").then((r) => r.json()),
  ]).then(([h, p, o]) => {
    const hNorm = {};
    const pNorm = {};
    Object.entries(h || {}).forEach(([k, v]) => {
      const nk = normalizeStatementCode(k);
      hNorm[nk] = v;
      // Also allow lowercase suffix variants (e.g., H350i)
      if (nk.endsWith("I")) hNorm[`${nk.slice(0, -1)}i`] = v;
    });
    Object.entries(p || {}).forEach(([k, v]) => {
      const nk = normalizeStatementCode(k);
      pNorm[nk] = v;
    });
    Object.entries(o || {}).forEach(([k, v]) => {
      const nk = normalizeStatementCode(k);
      if (nk.startsWith("H") || nk.startsWith("EUH")) hNorm[nk] = v;
      if (nk.startsWith("P")) pNorm[nk] = v;
    });
    H_MAP = hNorm;
    P_MAP = pNorm;
  });
}

function renderStatements(raw, map) {
  const wrap = document.createElement("div");
  wrap.className = "stmts";
  if (!raw) return wrap;
  const parts = raw
    .split(/[,;|]/)
    .map((t) => t.trim())
    .filter(Boolean);
  if (!parts.length) {
    wrap.textContent = raw;
    return wrap;
  }
  // TOUTES les puces sont rendues, et c'est le CSS qui masque les surnumeraires en mode
  // compact (`.stmts .stmt:not(.stmt-more):nth-of-type(n+4)`). Faire la troncature ici, en
  // JS, empecherait la bascule « Hauteur auto » de reveler les codes : il faudrait
  // re-rendre tout le tableau a chaque changement de mode. En CSS, la bascule est
  // instantanee et ne touche pas aux donnees.
  // Mesures : precautionary_statements a une mediane de 12 codes et un maximum de 25.
  const MAX_CHIPS = 3;
  const hidden = parts.slice(MAX_CHIPS);
  parts.forEach((code) => {
    const el = document.createElement("span");
    el.className = "stmt";
    el.textContent = code;
    const norm = normalizeStatementCode(code);
    let text = map[norm];
    if (!text && norm.endsWith("I")) {
      text = map[`${norm.slice(0, -1)}i`];
    }
    if (text) el.dataset.tip = text;
    el.addEventListener("mouseenter", () => {
      const rect = el.getBoundingClientRect();
      const maxWidth = Math.min(720, window.innerWidth * 0.8);
      const overflowRight = rect.left + maxWidth > window.innerWidth;
      const overflowLeft = rect.right - maxWidth < 0;
      if (overflowRight && !overflowLeft) {
        el.dataset.tipPos = "right";
      } else {
        el.dataset.tipPos = "left";
      }
    });
    wrap.appendChild(el);
  });
  // Compteur du reste : porte en infobulle la liste complete des codes masques, avec leur
  // libelle quand le glossaire le connait. Le CSS le masque en mode « Hauteur auto »,
  // ou toutes les puces sont visibles et ou il n'aurait plus de sens.
  if (hidden.length) {
    const more = document.createElement("span");
    more.className = "stmt stmt-more";
    more.textContent = `+${hidden.length}`;
    more.dataset.tip = hidden
      .map((code) => {
        const norm = normalizeStatementCode(code);
        const text = map[norm] || map[`${norm.slice(0, -1)}i`];
        return text ? `${code} — ${text}` : code;
      })
      .join("\n");
    more.addEventListener("mouseenter", () => {
      const rect = more.getBoundingClientRect();
      const maxWidth = Math.min(720, window.innerWidth * 0.8);
      more.dataset.tipPos =
        rect.left + maxWidth > window.innerWidth && rect.right - maxWidth >= 0 ? "right" : "left";
    });
    wrap.appendChild(more);
  }
  return wrap;
}

async function fetchColumns() {
  const res = await fetch("api/columns");
  const data = await res.json();
  const available = data.columns || [];
  state.columns = viewColumns.filter((c) => {
    // Verifier existence dans DB
    let exists;
    if (c === "mass_volume") {
      exists = available.includes("mass (g)") || available.includes("volume (l)");
    } else {
      exists = available.includes(c);
    }

    // Verifier visibilite (colonnes toggleables seulement)
    if (c in columnVisibility) {
      return exists && columnVisibility[c];
    }
    return exists;
  });
  renderHeader();
}

// Colonnes affichees qui ne correspondent a AUCUNE colonne de la base : le backend refuse
// de trier dessus (search.py n'accepte `sort` que s'il figure dans les colonnes reelles).
// Les presenter comme triables promet une action qui n'arrive jamais.
const NOT_SORTABLE = new Set(["mass_volume"]);

function renderHeader() {
  const row = document.createElement("tr");

  // Add empty header for edit column if editing is enabled.
  // Pas de style inline ici : `th.style.width` l'emporterait sur la regle CSS
  // `#table th:not([data-col])`, qui fixe la largeur de cette colonne a 44px.
  if (window.EDIT_ENABLED) {
    const th = document.createElement("th");
    th.textContent = "";
    th.className = "not-sortable";
    row.appendChild(th);
  }

  state.columns.forEach((col) => {
    const th = document.createElement("th");
    th.textContent = columnLabels[col] || col;
    th.dataset.col = col;

    const sortable = !NOT_SORTABLE.has(col);
    th.classList.add(sortable ? "sortable" : "not-sortable");
    if (!sortable) {
      th.title = "Colonne calculee : non triable";
      row.appendChild(th);
      return;
    }
    th.title = `Trier par ${columnLabels[col] || col}`;

    if (state.sort === col) {
      th.classList.add(state.dir === "asc" ? "sort-asc" : "sort-desc");
      // aria-sort ne se pose QUE sur la colonne active (spec ARIA) : le poser partout
      // reviendrait a annoncer plusieurs tris simultanes aux lecteurs d'ecran.
      th.setAttribute("aria-sort", state.dir === "asc" ? "ascending" : "descending");
    }
    th.addEventListener("click", () => {
      if (state.sort === col) {
        state.dir = state.dir === "asc" ? "desc" : "asc";
      } else {
        state.sort = col;
        state.dir = "asc";
      }
      // Changer de tri reordonne l'ensemble du jeu de resultats : rester page 12
      // afficherait une tranche sans rapport avec ce qu'on regardait.
      state.offset = 0;
      renderHeader();
      search();
    });
    row.appendChild(th);
  });

  // Ligne de filtres : un champ par colonne affichee. Sans data-col sur ces th : les
  // largeurs viennent de la premiere ligne (table-layout: fixed) et les regles
  // `th[data-col=...]` ne doivent viser qu'elle.
  const filterRow = document.createElement("tr");
  filterRow.className = "filter-row";
  if (window.EDIT_ENABLED) filterRow.appendChild(document.createElement("th"));
  state.columns.forEach((col) => {
    const th = document.createElement("th");
    const input = document.createElement("input");
    input.type = "search";
    input.placeholder = "…";
    input.value = state.filters[col] || "";
    input.setAttribute("aria-label", `Filtrer ${columnLabels[col] || col}`);
    input.addEventListener("input", () => onFilterInput(col, input.value));
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && input.value) {
        input.value = "";
        onFilterInput(col, "");
      }
    });
    th.appendChild(input);
    filterRow.appendChild(th);
  });

  thead.innerHTML = "";
  thead.appendChild(row);
  thead.appendChild(filterRow);
}

// Seul search() est rappele en tapant, jamais renderHeader() : reconstruire le thead
// ferait perdre le focus du champ en cours de saisie.
const debouncedSearch = debounce(() => search(), 120);

function onFilterInput(col, value) {
  const v = value.trim();
  if (v) state.filters[col] = v;
  else delete state.filters[col];
  state.offset = 0;
  debouncedSearch();
}

// Filtres des seules colonnes affichees : masquer une colonne via son bouton ne doit pas
// laisser un filtre invisible actif sur le tableau.
function activeFilters() {
  return Object.entries(state.filters).filter(([col]) => state.columns.includes(col));
}

async function search() {
  const params = new URLSearchParams({
    q: state.q,
    sort: state.sort,
    dir: state.dir,
    limit: String(state.limit),
    offset: String(state.offset),
  });
  activeFilters().forEach(([col, value]) => params.set(`f_${col}`, value));
  if (state.loc) params.set("loc", state.loc);
  const res = await fetch(`api/search?${params.toString()}`);
  const data = await res.json();
  renderRows(data.rows || []);

  // « 201–400 / 2412 lignes » plutot que « 200 / 2412 » : sans la borne basse, rien
  // n'indiquait quelle tranche on regardait — ni meme qu'il en existait d'autres.
  const total = data.total || 0;
  const returned = data.returned || 0;
  const from = total === 0 ? 0 : state.offset + 1;
  const to = state.offset + returned;
  stats.textContent = total ? `${from}–${to} / ${total} lignes` : "0 ligne";
  statsCas.textContent = `CAS ${data.with_cas}`;
  statsRisques.textContent = `Risques ${data.with_risks}`;
  if (statsSdsCount) statsSdsCount.textContent = `SDS ${data.with_sds || 0}`;
  const actifs = state.q ? [`"${state.q}"`] : [];
  activeFilters().forEach(([col, value]) => actifs.push(`${columnLabels[col] || col}: "${value}"`));
  meta.textContent = actifs.length ? `Filtre: ${actifs.join(", ")}` : "";
  renderLocationChip();
  renderPagination(total);
}

function renderRows(rows) {
  tbody.innerHTML = "";
  rows.forEach((row) => {
    const tr = document.createElement("tr");

    // Add edit button at the start if editing is enabled
    if (window.EDIT_ENABLED) {
      const tdEdit = document.createElement("td");
      const btn = document.createElement("button");
      btn.className = "btn-edit";
      btn.textContent = "-";
      btn.title = "Modifier";
      btn.onclick = () => EditModal.open(row.rowid);
      tdEdit.appendChild(btn);
      tr.appendChild(tdEdit);
    }

    state.columns.forEach((col) => {
      const td = document.createElement("td");
      // Permet de cibler une colonne en CSS (largeurs, alignement a droite) sans dependre
      // de la position de la cellule, qui varie selon les colonnes affichees.
      td.dataset.col = col;
      if (col === "product_name_complete") {
        const wrap = document.createElement("div");
        wrap.className = "cell-stack";
        const codeProduit = row["code_produit"] || "";
        const product = row["product_name_complete"] || "";
        const chemical = row["chemical_name"] || "";
        const formula = row["molecular_formula"] || "";
        const purity = row["purity_grade"] || "";

        if (product) {
          const line = document.createElement("div");
          line.className = "cell-title";
          line.textContent = product;
          wrap.appendChild(line);
        }
        // Cette cellule empilait jusqu'a CINQ lignes (nom, nom chimique, formule, purete,
        // code) : a elle seule elle portait la hauteur de ligne a ~107px, soit 7 lignes
        // visibles. Les quatre informations secondaires tiennent sur une seule ligne
        // secondaire, tronquee ; le detail complet reste accessible en infobulle (td.title).
        const secondaire = [chemical, formula, purity, codeProduit && `Code: ${codeProduit}`]
          .filter(Boolean)
          .join("  ·  ");
        if (secondaire) {
          const line = document.createElement("div");
          line.className = "cell-sub";
          line.textContent = secondaire;
          wrap.appendChild(line);
        }
        td.title = [product, chemical, formula, purity, codeProduit && `Code: ${codeProduit}`]
          .filter(Boolean)
          .join("\n");
        td.appendChild(wrap);
      } else if (col === "mass_volume") {
        const mass = row["mass (g)"] || "";
        const volume = row["volume (l)"] || "";
        const parts = [];
        if (mass) parts.push(`${mass} g`);
        if (volume) parts.push(`${volume} L`);
        td.textContent = parts.join(" / ");
      } else if (col === "pictograms") {
        td.appendChild(renderPictograms(row[col] || ""));
      } else if (col === "place") {
        const raw = row[col] || "";
        const lines = raw.split("/").map(l => l.trim()).filter(Boolean);
        if (lines.length) {
          const wrap = document.createElement("div");
          wrap.className = "cell-stack";
          // Deux niveaux au maximum : au-dela, l'emplacement redevient un empileur de
          // lignes et regagne la hauteur qu'on vient de retirer a la colonne identite.
          const titre = lines[0];
          const reste = lines.slice(1).join(" / ");
          [titre, reste].filter(Boolean).forEach((line, i) => {
            const div = document.createElement("div");
            div.className = i === 0 ? "cell-title" : "cell-sub";
            div.textContent = line;
            wrap.appendChild(div);
          });
          td.title = lines.join(" / ");
          td.appendChild(wrap);
        }
      } else if (col === "cas_numbers" && row.sds_url) {
        const a = document.createElement("a");
        a.href = row.sds_url;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = row[col] || "";
        td.title = `${row[col] || ""} — ouvrir la SDS`;
        td.appendChild(a);
      } else if (col === "hazard_statements_text") {
        // Pas de td.title ici : chaque puce porte deja son infobulle CSS (data-tip) et le
        // compteur +N liste le reste. Un title natif en plus afficherait deux bulles.
        const text = row["hazard_statements"] || row[col] || "";
        if (text) td.appendChild(renderStatements(text, H_MAP));
      } else if (col === "precautionary_statements_text") {
        const text = row["precautionary_statements"] || row[col] || "";
        if (text) td.appendChild(renderStatements(text, P_MAP));
      } else {
        // Plus de `.wrap` (white-space: normal) sur hint / storage / reference_person /
        // project_name : avec des medianes de 186 et 153 caracteres, ces deux colonnes
        // etaient la cause directe des lignes hautes. Elles sont desormais tronquees par
        // le CSS, et le texte integral reste lisible au survol.
        const text = row[col] || "";
        td.textContent = text;
        if (text) td.title = text;
      }
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
}

const onInput = debounce((e) => {
  state.q = e.target.value.trim();
  // Un nouveau filtre produit un nouveau jeu de resultats : rester a l'offset courant
  // afficherait une page vide des que le filtre reduit le total sous cet offset.
  state.offset = 0;
  search();
}, 120);

searchInput.addEventListener("input", onInput);

// « / » place le focus dans la recherche depuis n'importe ou (sauf si on tape deja dans un
// champ). Echap vide la recherche. Deux gestes de moins a la souris.
document.addEventListener("keydown", (e) => {
  const dansUnChamp = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
  if (e.key === "/" && !dansUnChamp) {
    e.preventDefault();
    searchInput.focus();
    searchInput.select();
  } else if (e.key === "Escape" && e.target === searchInput && searchInput.value) {
    searchInput.value = "";
    onInput({ target: searchInput });
  }
});

// --- Pagination ------------------------------------------------------------------------

function renderPagination(total) {
  const pageCount = Math.max(1, Math.ceil(total / state.limit));
  const page = Math.floor(state.offset / state.limit) + 1;
  pagerInfos.forEach((el) => {
    el.textContent = `Page ${page} / ${pageCount}`;
  });
  pagerPrevs.forEach((btn) => {
    btn.disabled = state.offset <= 0;
  });
  pagerNexts.forEach((btn) => {
    btn.disabled = state.offset + state.limit >= total;
  });
}

// Changer de page laisse le regard en bas de la liste, la ou se trouve le pager : on
// remonte a la barre de recherche. Le bandeau est sticky, donc sa hauteur est mesuree AU
// MOMENT du defilement, sinon la barre atterrit masquee derriere.
function scrollToSearch() {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const behavior = reduce ? "auto" : "smooth";
  const target = document.querySelector(".controls");
  if (!target) {
    window.scrollTo({ top: 0, behavior });
    return;
  }
  const header = document.querySelector(".site-header");
  const headerH = header ? header.getBoundingClientRect().height : 0;
  const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - headerH - 8);
  // Uniquement vers le HAUT : en mise en page app-screen la page ne defile pas, et
  // descendre pour « atteindre » la barre secouerait l'ecran sans raison.
  if (window.scrollY <= top) return;
  window.scrollTo({ top, behavior });
}

// Le meme gestionnaire est branche sur tous les pagers presents dans la page.
function goToPage(mutateOffset) {
  return () => {
    mutateOffset();
    search();
    scrollToSearch();
  };
}

pagerPrevs.forEach((btn) =>
  btn.addEventListener(
    "click",
    goToPage(() => {
      state.offset = Math.max(0, state.offset - state.limit);
    })
  )
);
pagerNexts.forEach((btn) =>
  btn.addEventListener(
    "click",
    goToPage(() => {
      state.offset += state.limit;
    })
  )
);
pagerSizes.forEach((sel) =>
  sel.addEventListener(
    "change",
    goToPage(() => {
      state.limit = parseInt(sel.value, 10) || 200;
      state.offset = 0;
      // Garder tous les selecteurs sur la meme taille de page.
      pagerSizes.forEach((other) => {
        other.value = sel.value;
      });
    })
  )
);

// Export button handler
document.getElementById("export-btn").addEventListener("click", () => {
  const params = new URLSearchParams({
    q: state.q,
    format: "txt"
  });
  window.location.href = `api/export?${params.toString()}`;
});

// Toggle buttons initialization.
// Les boutons sont generes dynamiquement a partir de viewColumns : toute colonne
// presente dans columnVisibility obtient un bouton (dans l'ordre d'affichage).
// Les colonnes d'identite (absentes de columnVisibility) n'ont pas de bouton.
function initToggleButtons() {
  const toggleRow = document.getElementById("toggle-row");
  if (!toggleRow) return;
  toggleRow.innerHTML = "";

  viewColumns
    .filter((col) => col in columnVisibility)
    .forEach((col) => {
      const btn = document.createElement("button");
      btn.className = "toggle-btn";
      btn.dataset.column = col;
      btn.textContent = columnLabels[col] || col;
      btn.classList.toggle("active", columnVisibility[col]);

      btn.addEventListener("click", () => {
        columnVisibility[col] = !columnVisibility[col];
        btn.classList.toggle("active", columnVisibility[col]);
        saveColumnVisibility();
        fetchColumns().then(() => search());
      });

      toggleRow.appendChild(btn);
    });
}

// Lien partageable / QR d'armoire : ?loc=<id>, ?q=..., ?f_<colonne>=... sont lus au
// chargement. Seul `loc` reste affiche comme pastille : c'est le cas du telephone
// devant une armoire, qui doit voir d'un coup d'oeil quel rangement il regarde.
async function applyUrlParams() {
  const params = new URLSearchParams(window.location.search);
  state.q = (params.get("q") || "").trim();
  if (state.q) searchInput.value = state.q;
  params.forEach((value, key) => {
    if (key.startsWith("f_") && value.trim()) state.filters[key.slice(2)] = value.trim();
  });
  state.loc = (params.get("loc") || "").trim();
  if (state.loc) {
    try {
      const data = await (await fetch("api/locations")).json();
      const found = (data.locations || []).find((l) => l.id === state.loc);
      state.locLabel = found ? found.label : state.loc;
    } catch {
      state.locLabel = state.loc;
    }
  }
}

function renderLocationChip() {
  let chip = document.getElementById("loc-chip");
  if (!state.loc) {
    if (chip) chip.remove();
    return;
  }
  if (!chip) {
    chip = document.createElement("button");
    chip.id = "loc-chip";
    chip.type = "button";
    chip.className = "loc-chip";
    chip.title = "Retirer le filtre d'emplacement";
    chip.addEventListener("click", () => {
      state.loc = "";
      state.locLabel = "";
      state.offset = 0;
      const url = new URL(window.location.href);
      url.searchParams.delete("loc");
      history.replaceState(null, "", url);
      search();
    });
    meta.before(chip);
  }
  chip.textContent = `📍 ${state.locLabel} ✕`;
}

(async function init() {
  await applyUrlParams();
  loadColumnVisibility();
  initToggleButtons();
  initRowHeight();
  await loadStatementMaps();
  await fetchColumns();
  await search();
})();
