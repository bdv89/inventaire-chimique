/**
 * edit.js - Inventory editing functionality (separate from app.js display logic)
 * Provides modal-based editing with Basic Auth support.
 */

// Editable fields configuration
const EDITABLE_FIELDS = [
  { key: "product_name_complete", label: "Nom du produit", type: "text" },
  { key: "chemical_name", label: "Nom chimique", type: "text" },
  { key: "cas_numbers", label: "Numero CAS", type: "text", validate: "cas" },
  { key: "place", label: "Emplacement", type: "text" },
  { key: "location_id", label: "Armoire (QR)", type: "location" },
  { key: "mass (g)", label: "Masse (g)", type: "number" },
  { key: "volume (l)", label: "Volume (L)", type: "number" },
  { key: "purity_grade", label: "Purete", type: "text" },
  { key: "pictograms", label: "Pictogrammes", type: "text", hint: "GHS01, GHS02, ..." },
  { key: "hazard_statements", label: "Phrases H", type: "text", hint: "H200, H201, ..." },
  { key: "precautionary_statements", label: "Phrases P", type: "text", hint: "P101, P102, ..." },
  { key: "code_produit", label: "Code produit", type: "text" },
  { key: "reference_person", label: "Référent", type: "text" },
  { key: "project_name", label: "Projet", type: "text" },
  { key: "hint", label: "Hint", type: "text" },
  { key: "storage", label: "Storage", type: "text" },
];

// Un flacon = une ligne : le compteur cree N lignes distinctes, chacune
// modifiable et supprimable seule. Doit rester aligne sur MAX_CREATE_COUNT
// de app/routes/inventory.py, qui est le vrai garde-fou (l'ecriture est
// ouverte sans authentification, `max` sur l'input ne protege de rien).
const MAX_CREATE_COUNT = 20;

// Le champ « Nombre d'exemplaires » se glisse juste apres ce champ de
// EDITABLE_FIELDS, plutot qu'en fin de formulaire.
const COUNT_AFTER = "purity_grade";

// Current row being edited
let currentRowId = null;
let currentVersion = null;

// Write operations are open (no password required); rate-limited server-side.
async function authFetch(url, options = {}) {
  options.headers = {
    ...options.headers,
    "Content-Type": "application/json",
  };

  const resp = await fetch(url, options);

  if (resp.status === 429) {
    throw new Error("Trop de requetes, reessayez dans un instant");
  }

  return resp;
}

// CAS number validation
function validateCAS(cas) {
  const casRegex = /^\d{2,7}-\d{2}-\d$/;
  if (!cas) return { valid: true };

  const parts = cas.split(/[,;|]/).map((c) => c.trim()).filter(Boolean);
  for (const part of parts) {
    if (!casRegex.test(part)) {
      return { valid: false, message: `Format CAS invalide: ${part}` };
    }
    // Checksum validation
    const clean = part.replace(/-/g, "");
    const checkDigit = parseInt(clean[clean.length - 1], 10);
    let sum = 0;
    for (let i = clean.length - 2; i >= 0; i--) {
      sum += parseInt(clean[i], 10) * (clean.length - 1 - i);
    }
    if (sum % 10 !== checkDigit) {
      return { valid: false, message: `Checksum CAS invalide: ${part}` };
    }
  }
  return { valid: true };
}

// Modal management
function getModal() {
  return document.getElementById("edit-modal");
}

function showModal() {
  const modal = getModal();
  if (modal) {
    modal.classList.remove("hidden");
    document.body.style.overflow = "hidden";
  }
}

function hideModal() {
  const modal = getModal();
  if (modal) {
    modal.classList.add("hidden");
    document.body.style.overflow = "";
  }
  currentRowId = null;
  currentVersion = null;
  pickerGroups = [];
  pickerIndex = -1;
  clearTimeout(pickerDebounce);
}

// Champ « Nombre d'exemplaires », creation seulement.
//
// L'id est volontairement hors du schema `field-<cle>` : buildForm et
// getFormData iterent tous deux sur EDITABLE_FIELDS, y ajouter le compteur
// l'enverrait comme colonne de la table inventory. L'id distinct suffit a
// l'exclure, sans condition a ecrire dans getFormData.
function buildCountField() {
  const div = document.createElement("div");
  div.className = "form-group";

  const label = document.createElement("label");
  label.textContent = "Nombre d'exemplaires";
  label.htmlFor = "create-count";

  const input = document.createElement("input");
  input.type = "number";
  input.id = "create-count";
  input.value = "1";
  input.min = "1";
  input.max = String(MAX_CREATE_COUNT);
  input.step = "1";
  input.title = `Cree autant de lignes identiques (1 a ${MAX_CREATE_COUNT})`;

  div.appendChild(label);
  div.appendChild(input);
  return div;
}

// Emplacements normalises (table `locations`) : charges une fois, a la premiere
// ouverture du formulaire. Liste vide = base pas encore normalisee, le champ
// n'est alors simplement pas rendu.
let LOCATIONS = null;
async function loadLocations() {
  if (LOCATIONS) return LOCATIONS;
  try {
    const data = await (await fetch("api/locations")).json();
    LOCATIONS = data.locations || [];
  } catch {
    LOCATIONS = [];
  }
  return LOCATIONS;
}

function buildLocationSelect(field, value) {
  const select = document.createElement("select");
  select.id = `field-${field.key}`;
  select.name = field.key;
  const none = document.createElement("option");
  none.value = "";
  none.textContent = "— non classé —";
  select.appendChild(none);
  (LOCATIONS || []).forEach((loc) => {
    const opt = document.createElement("option");
    opt.value = loc.id;
    opt.textContent = loc.label;
    select.appendChild(opt);
  });
  // Valeur inconnue de la table (id supprime) : gardee telle quelle plutot qu'effacee
  // en silence a l'enregistrement.
  if (value && !(LOCATIONS || []).some((l) => l.id === value)) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = value;
    select.appendChild(opt);
  }
  select.value = value || "";
  return select;
}

// Build form fields
function buildForm(row = {}) {
  const form = document.getElementById("edit-form");
  if (!form) return;

  form.innerHTML = "";
  // Pas d'etiquette a imprimer pour une ligne qui n'existe pas encore.
  const printBtn = document.getElementById("edit-print-btn");
  if (printBtn) printBtn.hidden = currentRowId === null;
  // Le compteur n'est rendu qu'en creation (currentRowId vaut null, pose par
  // EditModal.create() ; open() l'a deja renseigne en modification).
  let countInserted = false;

  EDITABLE_FIELDS.forEach((field) => {
    if (field.type === "location" && !(LOCATIONS || []).length) return;

    const div = document.createElement("div");
    div.className = "form-group";

    const label = document.createElement("label");
    label.textContent = field.label;
    label.htmlFor = `field-${field.key}`;

    if (field.type === "location") {
      div.appendChild(label);
      div.appendChild(buildLocationSelect(field, row[field.key]));
      form.appendChild(div);
      return;
    }

    const input = document.createElement("input");
    input.type = field.type === "number" ? "number" : "text";
    input.id = `field-${field.key}`;
    input.name = field.key;
    input.value = row[field.key] || "";
    if (field.type === "number") {
      input.step = "any";
      input.min = "0";
    }
    if (field.hint) {
      input.placeholder = field.hint;
    }

    div.appendChild(label);
    div.appendChild(input);

    // Add validation warning container
    if (field.validate) {
      const warning = document.createElement("div");
      warning.className = "field-warning hidden";
      warning.id = `warning-${field.key}`;
      div.appendChild(warning);

      input.addEventListener("blur", () => {
        if (field.validate === "cas") {
          const result = validateCAS(input.value);
          if (!result.valid) {
            warning.textContent = result.message;
            warning.classList.remove("hidden");
          } else {
            warning.classList.add("hidden");
          }
        }
      });
    }

    form.appendChild(div);

    // Le compteur se place juste apres Purete, dans le bloc identite du produit,
    // et non en fin de formulaire : il se lit avec Masse / Volume, la quantite
    // etant la seule chose qui reste a saisir apres reprise d'un modele.
    if (currentRowId === null && field.key === COUNT_AFTER) {
      form.appendChild(buildCountField());
      countInserted = true;
    }
  });

  // Filet : si COUNT_AFTER disparaissait de EDITABLE_FIELDS, le champ serait
  // perdu en silence. Mieux vaut le remettre en fin de formulaire.
  if (currentRowId === null && !countInserted) {
    form.appendChild(buildCountField());
  }
}

// Get form data
function getFormData() {
  const data = {};
  EDITABLE_FIELDS.forEach((field) => {
    const input = document.getElementById(`field-${field.key}`);
    if (input) {
      data[field.key] = input.value;
    }
  });
  return data;
}

// Show status message
function showStatus(message, isError = false) {
  const status = document.getElementById("edit-status");
  if (status) {
    status.textContent = message;
    status.className = isError ? "edit-status error" : "edit-status success";
    status.classList.remove("hidden");
    setTimeout(() => status.classList.add("hidden"), 3000);
  }
}

// ---------------------------------------------------------------------------
// Etape 1 : selecteur de modele (creation seulement)
//
// On ne remplit pas un formulaire au fil de la frappe : on choisit un flacon
// deja inventorie et on le reprend. La donnee vient uniquement de l'inventaire
// local (endpoint api/suggest) : ni reseau externe, ni cache a gerer.
// ---------------------------------------------------------------------------

// La quantite est propre au flacon : seule chose qui reste a saisir apres
// reprise d'un modele, et ou se pose le focus.
const NOT_CLONED = ["mass (g)", "volume (l)"];

const DETAIL_FIELDS = [
  { key: "cas_numbers", label: "CAS" },
  { key: "chemical_name", label: "Nom chimique" },
  { key: "iupac_name", label: "IUPAC" },
  { key: "molecular_formula", label: "Formule" },
  { key: "purity_grade", label: "Purete" },
  { key: "pictograms", label: "Pictogrammes" },
  { key: "hazard_statements", label: "Phrases H" },
  { key: "precautionary_statements", label: "Phrases P" },
  { key: "place", label: "Emplacement" },
  { key: "code_produit", label: "Code produit" },
  { key: "sds_path", label: "FDS", transform: (v) => String(v).split(/[\\/]/).pop() },
];

let pickerGroups = [];
let pickerIndex = -1;
let pickerDebounce = null;
let pickerRequestId = 0;

function setStep(step) {
  const picker = step === "picker";
  document.getElementById("picker-step").classList.toggle("hidden", !picker);
  document.getElementById("form-step").classList.toggle("hidden", picker);
  // Le selecteur a besoin d'un modal plus large que le formulaire.
  getModal().classList.toggle("picker-mode", picker);
}

async function fetchTemplates(q) {
  // Une reponse en retard ne doit jamais ecraser une frappe plus recente.
  const requestId = ++pickerRequestId;
  let groups = [];
  try {
    const resp = await fetch(`api/suggest?q=${encodeURIComponent(q)}`);
    if (resp.ok) {
      groups = (await resp.json()).groups || [];
    }
  } catch (err) {
    console.error("suggest:", err);
  }
  if (requestId !== pickerRequestId) return;
  pickerGroups = groups;
  renderPickerList();
}

function renderPickerList() {
  const list = document.getElementById("picker-list");
  const input = document.getElementById("picker-input");
  list.innerHTML = "";

  pickerGroups.forEach((group, i) => {
    const li = document.createElement("li");
    li.className = "picker-option";
    li.id = `picker-opt-${i}`;
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", "false");

    const name = document.createElement("span");
    name.className = "picker-option-name";
    name.textContent = group.row.product_name_complete || "(sans nom)";

    const meta = document.createElement("span");
    meta.className = "picker-option-meta";
    const plural = group.count > 1 ? "s" : "";
    meta.textContent = `${group.row.cas_numbers || "sans CAS"} — ${group.count} ligne${plural}`;

    li.appendChild(name);
    li.appendChild(meta);
    li.addEventListener("click", () => selectTemplate(i));
    li.addEventListener("dblclick", () => EditModal.take());
    list.appendChild(li);
  });

  const n = pickerGroups.length;
  input.setAttribute("aria-expanded", n ? "true" : "false");
  document.getElementById("picker-count").textContent = n
    ? `${n} produit${n > 1 ? "s" : ""} existant${n > 1 ? "s" : ""}`
    : "Aucun produit existant ne correspond — creez une fiche vierge";

  selectTemplate(n ? 0 : -1);
}

function selectTemplate(index) {
  pickerIndex = index;
  const input = document.getElementById("picker-input");

  document.querySelectorAll(".picker-option").forEach((li, i) => {
    const active = i === index;
    li.classList.toggle("active", active);
    li.setAttribute("aria-selected", active ? "true" : "false");
    if (active) li.scrollIntoView({ block: "nearest" });
  });

  if (index >= 0) {
    input.setAttribute("aria-activedescendant", `picker-opt-${index}`);
  } else {
    input.removeAttribute("aria-activedescendant");
  }

  document.getElementById("picker-take").disabled = index < 0;
  renderPickerDetail(pickerGroups[index]);
}

function renderPickerDetail(group) {
  const detail = document.getElementById("picker-detail");
  detail.innerHTML = "";

  if (!group) {
    const empty = document.createElement("p");
    empty.className = "picker-detail-empty";
    empty.textContent = "Selectionnez un produit pour voir sa fiche.";
    detail.appendChild(empty);
    return;
  }

  const title = document.createElement("h3");
  title.textContent = group.row.product_name_complete || "(sans nom)";
  detail.appendChild(title);

  const dl = document.createElement("dl");
  DETAIL_FIELDS.forEach((field) => {
    const value = group.row[field.key];
    if (!value) return;
    const dt = document.createElement("dt");
    dt.textContent = field.label;
    const dd = document.createElement("dd");
    dd.textContent = field.transform ? field.transform(value) : value;
    dl.appendChild(dt);
    dl.appendChild(dd);
  });
  detail.appendChild(dl);
}

// Navigation clavier : le focus reste dans le champ, la selection se deplace
// dans la listbox (pattern combobox).
function initPicker() {
  const input = document.getElementById("picker-input");
  if (!input) return;

  input.addEventListener("input", () => {
    clearTimeout(pickerDebounce);
    pickerDebounce = setTimeout(() => fetchTemplates(input.value), 200);
  });

  input.addEventListener("keydown", (e) => {
    if (!pickerGroups.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      selectTemplate(Math.min(pickerIndex + 1, pickerGroups.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      selectTemplate(Math.max(pickerIndex - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      EditModal.take();
    }
  });
}

// Public API
window.EditModal = {
  async open(rowid) {
    try {
      const resp = await fetch(`api/inventory/${rowid}`);
      if (!resp.ok) {
        alert("Erreur: ligne non trouvee");
        return;
      }
      const data = await resp.json();
      const row = data.row || {};

      currentRowId = rowid;
      currentVersion = row.version || 1;

      const title = document.getElementById("edit-modal-title");
      if (title) title.textContent = `Modifier: ${row.product_name_complete || ""}`;

      await loadLocations();
      buildForm(row);
      setStep("form");
      showModal();
    } catch (err) {
      alert("Erreur: " + err.message);
    }
  },

  // Etiquette du flacon ouvert : l'onglet Impression, pre-rempli avec cette ligne.
  printLabel() {
    if (currentRowId === null) return;
    window.open(`print.html?ids=${currentRowId}`, "_blank");
  },

  // Creation : on propose d'abord de reprendre un flacon existant.
  create() {
    loadLocations();
    currentRowId = null;
    currentVersion = null;

    const title = document.getElementById("edit-modal-title");
    if (title) title.textContent = "Nouvelle entree — reprendre un produit existant";

    const input = document.getElementById("picker-input");
    if (input) input.value = "";
    pickerGroups = [];
    renderPickerList();

    setStep("picker");
    showModal();
    if (input) input.focus();
    fetchTemplates("");
  },

  // Sortie de secours : le formulaire vierge d'avant.
  blank() {
    const title = document.getElementById("edit-modal-title");
    if (title) title.textContent = "Nouvelle entree";

    buildForm({});
    setStep("form");
  },

  // Reprise du modele selectionne : tout est copie sauf la quantite.
  take() {
    const group = pickerGroups[pickerIndex];
    if (!group) return;

    const template = { ...group.row };
    NOT_CLONED.forEach((key) => delete template[key]);

    const title = document.getElementById("edit-modal-title");
    if (title) {
      title.textContent = `Nouvelle entree : ${group.row.product_name_complete || ""}`;
    }

    buildForm(template);
    setStep("form");

    const quantity = document.getElementById(`field-${NOT_CLONED[0]}`);
    if (quantity) quantity.focus();
  },

  close() {
    hideModal();
  },

  async save() {
    const data = getFormData();

    // Capture avant tout : hideModal() remet currentRowId a null, un test fait
    // apres l'envoi serait donc toujours faux (une modification s'annoncait
    // « Entree creee »).
    const isCreate = !currentRowId;

    // Add version for conflict detection
    if (currentVersion !== null) {
      data._version = currentVersion;
    }

    // Creation en lot : la repetition est faite par le serveur, en une seule
    // requete. Boucler ici consommerait N unites du rate-limit (10/min) et un
    // 429 laisserait une creation partielle.
    if (isCreate) {
      const countInput = document.getElementById("create-count");
      const n = parseInt(countInput ? countInput.value : "1", 10);
      if (n > 1) {
        data._count = n;
      }
    }

    try {
      let resp;
      if (currentRowId) {
        // Update existing
        resp = await authFetch(`api/inventory/${currentRowId}`, {
          method: "PUT",
          body: JSON.stringify(data),
        });
      } else {
        // Create new
        resp = await authFetch("api/inventory", {
          method: "POST",
          body: JSON.stringify(data),
        });
      }

      const result = await resp.json();

      if (result.success) {
        hideModal();
        const created = result.created || 1;
        showStatus(
          !isCreate
            ? "Modification enregistree"
            : created > 1
              ? `${created} entrees creees`
              : "Entree creee"
        );
        // Refresh the table
        if (typeof search === "function") {
          search();
        }
      } else {
        showStatus(result.error || "Erreur inconnue", true);
      }
    } catch (err) {
      showStatus(err.message, true);
    }
  },

  async delete() {
    if (!currentRowId) return;

    if (!confirm("Voulez-vous vraiment supprimer cette entree?")) {
      return;
    }

    try {
      const resp = await authFetch(`api/inventory/${currentRowId}`, {
        method: "DELETE",
      });

      const result = await resp.json();

      if (result.success) {
        hideModal();
        showStatus("Entree supprimee");
        // Refresh the table
        if (typeof search === "function") {
          search();
        }
      } else {
        showStatus(result.error || "Erreur", true);
      }
    } catch (err) {
      showStatus(err.message, true);
    }
  },
};

// Check if editing is enabled and set up UI
async function initEdit() {
  try {
    const resp = await fetch("api/edit-enabled");
    const data = await resp.json();
    window.EDIT_ENABLED = data.enabled;

    if (data.enabled) {
      // Show add button if it exists
      const addBtn = document.getElementById("add-entry-btn");
      if (addBtn) {
        addBtn.classList.remove("hidden");
        addBtn.addEventListener("click", () => EditModal.create());
      }

      // Re-render table to show edit buttons (if app.js has already loaded)
      if (typeof renderHeader === "function") {
        renderHeader();
      }
      if (typeof search === "function") {
        search();
      }
    }
  } catch (err) {
    console.error("Failed to check edit status:", err);
    window.EDIT_ENABLED = false;
  }
}

// Close modal on escape key
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    hideModal();
  }
});

// Close modal when clicking outside.
// Un click part vers l'ancetre commun du mousedown et du mouseup : une
// selection de texte commencee dans un champ et relachee sur le fond
// arrivait ici avec e.target === modal et fermait la modale (saisie perdue).
// On exige donc que le geste ait aussi commence sur le fond.
let pointerDownTarget = null;
document.addEventListener("mousedown", (e) => {
  pointerDownTarget = e.target;
});

document.addEventListener("click", (e) => {
  const modal = getModal();
  if (modal && e.target === modal && pointerDownTarget === modal) {
    hideModal();
  }
});

// Initialize on load
initEdit();
initPicker();
