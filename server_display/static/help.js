/* Aide + tutoriel, partages par les 4 pages (inventaire, ICPE, stock, metriques).
   <dialog> natif : piege du focus, Escape et aria-modal sans code. Aucun innerHTML :
   tout le texte passe par textContent.
   Cle localStorage suffixee Exp : prod et exp sont servies depuis le meme hote, une cle sans
   suffixe fuirait de l'une a l'autre. NE PAS la copier en prod sans retirer le suffixe. */
(function () {
  var SEEN_KEY = "tutorialSeen";

  var SECTIONS = [
    ["Recherche", "Le champ « Rechercher » (bande 2) cherche dans le nom, le CAS et la formule. Le filtre de site restreint à un emplacement."],
    ["Filtres, tri, pagination", "Sous les titres, une ligne de saisie filtre chaque colonne. Cliquer un titre trie. La pagination est sous le tableau."],
    ["Colonnes", "Les boutons de la bande 3 affichent ou masquent les colonnes (pictogrammes, phrases H/P, hint…). Votre choix est mémorisé dans ce navigateur. Un bouton règle la hauteur des lignes."],
    ["IN / OUT", "Envoyez une vidéo pour déclarer l'entrée ou la sortie d'un flacon."],
    ["SDS", "Le bouton SDS + envoie une fiche PDF. Elle est liée au CAS exact du produit."],
    ["Ajouter un flacon", "« + » ouvre le sélecteur de modèles : tout est copié sauf la masse et le volume."],
    ["Nombre d'exemplaires", "Un flacon = une ligne. 5 exemplaires créent 5 lignes distinctes (maximum 20, création en une seule opération)."],
    ["Page Stock", "Une ligne par produit : nombre de flacons, masse et volume (jamais additionnés), répartis sur les sites, plus une colonne « Autre »."],
    ["ICPE et thème", "La page ICPE totalise par catégorie de danger. Le bouton 🌙 bascule clair/sombre."]
  ];

  var STEPS = [
    ["Bienvenue", "Cet inventaire liste les produits chimiques du laboratoire. Ce tutoriel dure cinq étapes ; « ? » rouvre l'aide à tout moment."],
    ["Chercher un produit", "Tapez un nom, un CAS ou une formule dans « Rechercher ». Les filtres sous les titres affinent colonne par colonne."],
    ["Lire un produit", "Pictogrammes et phrases H/P indiquent les dangers. Les boutons de la bande 3 choisissent les colonnes affichées."],
    ["Entrées, sorties, fiches SDS", "IN et OUT déclarent un mouvement par vidéo. SDS + rattache un PDF au CAS."],
    ["Ajouter un flacon", "« + » propose les produits existants comme modèle : un flacon = une ligne, avec un nombre d'exemplaires jusqu'à 20."]
  ];

  /* Page /inventory-exp/stock.html -> https://hote/inventory-exp : deduit de la page, pour
     que prod, exp et tout prefixe nginx donnent la bonne commande. */
  function baseUrl() {
    var path = location.pathname.replace(/[^\/]*$/, "").replace(/\/$/, "");
    return location.origin + path;
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function seen() {
    try { return localStorage.getItem(SEEN_KEY) === "1"; } catch (e) { return true; }
  }
  function markSeen() {
    try { localStorage.setItem(SEEN_KEY, "1"); } catch (e) { /* mode prive */ }
  }

  var dialog, body, title, footer, opener, step = 0;

  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "help-dialog";
    dialog.setAttribute("aria-labelledby", "help-title");
    var head = el("div", "help-head");
    title = el("h2", null, "");
    title.id = "help-title";
    var close = el("button", "help-close", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Fermer");
    close.addEventListener("click", function () { dialog.close(); });
    head.appendChild(title);
    head.appendChild(close);
    body = el("div", "help-body");
    footer = el("div", "help-foot");
    dialog.appendChild(head);
    dialog.appendChild(body);
    dialog.appendChild(footer);
    dialog.addEventListener("close", function () {
      markSeen();
      if (opener && opener.focus) opener.focus();
    });
    document.body.appendChild(dialog);
  }

  function button(label, primary, onClick) {
    var b = el("button", "help-action" + (primary ? " primary" : ""), label);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }

  function showHelp() {
    title.textContent = "Aide";
    body.textContent = "";
    SECTIONS.forEach(function (s) {
      body.appendChild(el("h3", null, s[0]));
      body.appendChild(el("p", null, s[1]));
    });
    body.appendChild(el("h3", null, "Accès MCP (lecture seule)"));
    body.appendChild(el("p", null,
      "Un assistant IA peut consulter l'inventaire en lecture seule. Aucune écriture n'est possible par ce canal. Dans un terminal :"));
    var code = el("code", "help-code", "claude mcp add --transport http inventaire " + baseUrl() + "/mcp");
    body.appendChild(code);
    footer.textContent = "";
    footer.appendChild(button("Revoir le tutoriel", false, function () { step = 0; showStep(); }));
    footer.appendChild(button("Fermer", true, function () { dialog.close(); }));
  }

  function showStep() {
    var last = step === STEPS.length - 1;
    title.textContent = "Tutoriel " + (step + 1) + "/" + STEPS.length + " — " + STEPS[step][0];
    body.textContent = "";
    body.appendChild(el("p", null, STEPS[step][1]));
    footer.textContent = "";
    if (step > 0) footer.appendChild(button("Précédent", false, function () { step--; showStep(); }));
    footer.appendChild(button(last ? "Terminer" : "Suivant", true, function () {
      if (last) dialog.close(); else { step++; showStep(); }
    }));
  }

  function open(mode, from) {
    if (!dialog) build();
    opener = from || document.activeElement;
    if (mode === "tutorial") { step = 0; showStep(); } else { showHelp(); }
    if (!dialog.open) dialog.showModal();
  }

  function typing(t) {
    return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  }

  function init() {
    var btn = document.getElementById("help-btn");
    if (btn) btn.addEventListener("click", function () { open("help", btn); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "?" && !typing(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        open("help", btn);
      }
    });
    /* Tutoriel automatique : premiere visite, page d'inventaire uniquement. */
    if (document.body.classList.contains("app-screen") && !seen()) open("tutorial", btn);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
