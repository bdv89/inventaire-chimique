/* Page Stock : une ligne par produit, tous ses flacons repliés dedans.
 *
 * Tout tient dans un seul appel a api/stock (~1700 produits) : le tri, le filtre
 * et la visibilite des colonnes sont donc instantanes cote client, sans
 * pagination ni aller-retour reseau. Le rendu passe par createElement et jamais
 * par innerHTML — les noms de produits viennent d'une saisie libre.
 */
'use strict';

(function () {
  var PLACE_LABELS = {
    smpc: 'SMPC',
    galvano: 'Galvano',
    solgel: 'Sol-gel',
    chips: 'Chips',
    autre: 'Autre',
  };

  /* Cle de PRODUCTION, sans suffixe. L'instance experimentale (260304-exp, port 8002)
     utilise "stockColumnVisibility" : les deux applications sont servies par le meme
     hote derriere nginx, donc /inventory/ et /inventory-exp/ partagent le meme
     localStorage. Sans cette distinction, masquer une colonne a l'essai la masquerait
     aussi aux utilisateurs reels. */
  var VISIBILITY_KEY = 'stockColumnVisibility';

  var tbody = document.getElementById('stock-tbody');
  var head = document.getElementById('stock-head');
  var meta = document.getElementById('meta');
  var searchInput = document.getElementById('search');
  var toggleRow = document.getElementById('toggle-row');

  var state = {
    groups: [],
    cols: [],
    sortKey: 'rows',
    sortDir: -1, // -1 descendant, 1 ascendant
    filter: '',
    // Seules les colonnes MASQUEES sont memorisees : une colonne inconnue est
    // donc visible par defaut, et un nouvel emplacement apparaitra tout seul
    // sans qu'il faille toucher a la valeur stockee.
    hidden: {},
  };

  /* ---- Visibilite des colonnes ------------------------------------------ */

  function loadVisibility() {
    try {
      var saved = localStorage.getItem(VISIBILITY_KEY);
      if (saved) state.hidden = JSON.parse(saved) || {};
    } catch (e) {}
  }

  function saveVisibility() {
    try {
      localStorage.setItem(VISIBILITY_KEY, JSON.stringify(state.hidden));
    } catch (e) {}
  }

  /* « Produit » n'est jamais masquable : sans lui le tableau devient une grille
     de nombres anonymes. Meme raison qui garde product_name_complete toujours
     visible sur la page d'inventaire. */
  function isVisible(col) {
    return col.key === 'name' || !state.hidden[col.key];
  }

  function visibleColumns() {
    return state.cols.filter(isVisible);
  }

  function renderToggles() {
    toggleRow.innerHTML = '';
    state.cols.forEach(function (col) {
      if (col.key === 'name') return;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'toggle-btn';
      btn.dataset.column = col.key;
      btn.textContent = col.label;
      btn.setAttribute('aria-pressed', isVisible(col) ? 'true' : 'false');
      btn.classList.toggle('active', isVisible(col));

      btn.addEventListener('click', function () {
        if (state.hidden[col.key]) delete state.hidden[col.key];
        else state.hidden[col.key] = true;

        // Masquer la colonne de tri laisserait un tableau trie sur un critere
        // invisible : on revient au tri par defaut.
        if (!isVisible(col) && state.sortKey === col.key) {
          state.sortKey = 'rows';
          state.sortDir = -1;
        }
        btn.classList.toggle('active', isVisible(col));
        btn.setAttribute('aria-pressed', isVisible(col) ? 'true' : 'false');
        saveVisibility();
        render();
      });

      toggleRow.appendChild(btn);
    });
  }

  /* ---- Formatage -------------------------------------------------------- */

  function num(n, digits) {
    return n.toLocaleString('fr-FR', { maximumFractionDigits: digits });
  }

  /* Les quantites vont du milligramme a la centaine de kilos : une unite fixe
     donnerait soit « 0,03 kg », soit « 125000 g ». L'unite suit la grandeur ;
     le tri, lui, porte toujours sur la valeur brute. */
  function formatMass(g) {
    return g < 1000 ? num(g, 1) + ' g' : num(g / 1000, 2) + ' kg';
  }

  function formatVolume(l) {
    return l < 1 ? num(l * 1000, 0) + ' mL' : num(l, 2) + ' L';
  }

  /* Masse et volume ne peuvent pas etre additionnes (colonnes exclusives, pas de
     densite en base). Un produit qui porte les deux affiche les deux. */
  function formatQty(massG, volumeL) {
    var parts = [];
    if (massG > 0) parts.push(formatMass(massG));
    if (volumeL > 0) parts.push(formatVolume(volumeL));
    return parts.length ? parts.join(' + ') : '–';
  }

  /* Filtre insensible aux accents : « methanol » doit trouver « Méthanol ».
     NFD separe la lettre de son accent, \p{Diacritic} enleve ensuite l'accent. */
  function fold(s) {
    return (s || '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
  }

  /* ---- Cellules --------------------------------------------------------- */

  function td(text, className) {
    var cell = document.createElement('td');
    cell.textContent = text;
    if (className) cell.className = className;
    if (text === '–') cell.classList.add('empty');
    return cell;
  }

  function cellName(group) {
    var cell = document.createElement('td');
    cell.textContent = group.name;
    cell.title = group.name;
    if (group.other_names.length) {
      var badge = document.createElement('span');
      badge.className = 'alias-badge';
      badge.textContent = '+' + group.other_names.length;
      badge.title = 'Également inventorié sous : ' + group.other_names.join(' · ');
      cell.appendChild(document.createTextNode(' '));
      cell.appendChild(badge);
    }
    return cell;
  }

  function cellRows(group) {
    var cell = document.createElement('td');
    cell.className = 'numeric';
    cell.appendChild(document.createTextNode(String(group.rows)));
    if (group.no_qty_rows > 0) {
      /* Sans ce marqueur, un total partiel se lit comme un total complet. */
      var warn = document.createElement('span');
      warn.className = 'qty-warn';
      warn.textContent = ' ⚠';
      warn.title = group.no_qty_rows +
        ' flacon(s) sans masse ni volume renseignés : le total est incomplet.';
      cell.appendChild(warn);
    }
    return cell;
  }

  function placeCell(pg) {
    return function (group) {
      var site = group.places[pg];
      var cell = td(site ? formatQty(site.mass_g, site.volume_l) : '–', 'numeric');
      if (site) cell.title = site.rows + ' flacon(s)';
      return cell;
    };
  }

  /* ---- Colonnes --------------------------------------------------------- */

  function buildColumns(placeGroups, groups) {
    var cols = [
      { key: 'name', label: 'Produit', sortable: true, type: 'text', cell: cellName },
      { key: 'cas', label: 'CAS', sortable: true, type: 'text',
        cell: function (g) { return td(g.cas || '–'); } },
      { key: 'rows', label: 'Flacons', sortable: true, type: 'num', cell: cellRows },
      { key: 'mass_g', label: 'Masse totale', sortable: true, type: 'num',
        cell: function (g) {
          return td(g.mass_g > 0 ? formatMass(g.mass_g) : '–', 'numeric');
        } },
      { key: 'volume_l', label: 'Volume total', sortable: true, type: 'num',
        cell: function (g) {
          return td(g.volume_l > 0 ? formatVolume(g.volume_l) : '–', 'numeric');
        } },
    ];

    /* « Autre » ne s'affiche que s'il contient reellement quelque chose : une
       colonne vide sur 1700 lignes est du bruit, mais la masquer alors qu'elle
       porte des flacons les ferait disparaitre du tableau. */
    placeGroups
      .filter(function (pg) {
        return groups.some(function (g) { return g.places[pg] && g.places[pg].rows > 0; });
      })
      .forEach(function (pg) {
        cols.push({
          key: 'place:' + pg,
          label: PLACE_LABELS[pg] || pg,
          sortable: false,
          cell: placeCell(pg),
        });
      });

    return cols;
  }

  function renderHead(cols) {
    head.innerHTML = '';
    cols.forEach(function (col) {
      var th = document.createElement('th');
      th.textContent = col.label;
      th.dataset.col = col.key;
      th.className = col.sortable ? 'sortable' : 'not-sortable';
      if (col.type === 'num' || col.key.indexOf('place:') === 0) th.classList.add('numeric');
      if (col.sortable && col.key === state.sortKey) {
        // Reutilise les regles globales th.sort-asc / th.sort-desc de styles.css.
        th.classList.add(state.sortDir === 1 ? 'sort-asc' : 'sort-desc');
      }
      if (col.sortable) {
        th.addEventListener('click', function () {
          if (state.sortKey === col.key) {
            state.sortDir = -state.sortDir;
          } else {
            state.sortKey = col.key;
            // Un nombre se lit d'abord du plus grand, un nom d'abord de A a Z.
            state.sortDir = col.type === 'num' ? -1 : 1;
          }
          render();
        });
      }
      head.appendChild(th);
    });
  }

  /* ---- Rendu ------------------------------------------------------------ */

  function compare(a, b) {
    var key = state.sortKey;
    var va = a[key];
    var vb = b[key];
    if (typeof va === 'number' || typeof vb === 'number') {
      return ((va || 0) - (vb || 0)) * state.sortDir;
    }
    // Les produits sans CAS se rangent en fin de liste plutot qu'en tete.
    if (!va && !vb) return 0;
    if (!va) return 1;
    if (!vb) return -1;
    return va.localeCompare(vb, 'fr', { sensitivity: 'base' }) * state.sortDir;
  }

  function matches(group) {
    if (!state.filter) return true;
    var needle = state.filter;
    if (fold(group.name).indexOf(needle) !== -1) return true;
    if (fold(group.cas).indexOf(needle) !== -1) return true;
    return group.other_names.some(function (n) {
      return fold(n).indexOf(needle) !== -1;
    });
  }

  function render() {
    var cols = visibleColumns();
    var visible = state.groups.filter(matches).sort(compare);

    renderHead(cols);

    var frag = document.createDocumentFragment();
    visible.forEach(function (group) {
      var tr = document.createElement('tr');
      cols.forEach(function (col) {
        var cell = col.cell(group);
        // Meme `data-col` que sur le `th` : le CSS peut ainsi viser une colonne
        // entiere (plafond de largeur, alignement) sans dependre de sa position,
        // qui varie avec les colonnes masquees.
        cell.dataset.col = col.key;
        tr.appendChild(cell);
      });
      frag.appendChild(tr);
    });
    tbody.innerHTML = '';
    tbody.appendChild(frag);

    meta.textContent =
      visible.length === state.groups.length
        ? state.groups.length + ' produits'
        : visible.length + ' produits sur ' + state.groups.length;
  }

  function renderCards(totals) {
    document.getElementById('card-rows').textContent = num(totals.rows, 0);
    document.getElementById('card-groups').textContent = num(totals.groups, 0);
    document.getElementById('card-mass').textContent = formatMass(totals.mass_g);
    document.getElementById('card-volume').textContent = formatVolume(totals.volume_l);

    var note = document.getElementById('note-no-qty');
    if (totals.no_qty_rows > 0) {
      note.innerHTML = '';
      var strong = document.createElement('strong');
      strong.textContent = totals.no_qty_rows + ' flacons ne portent ni masse ni volume.';
      note.appendChild(strong);
      note.appendChild(
        document.createTextNode(
          ' Ils sont comptés dans la colonne Flacons mais pas dans les totaux, qui' +
            ' sous-estiment donc le stock réel. Les produits concernés portent un ⚠.'
        )
      );
    }
  }

  /* ---- Chargement ------------------------------------------------------- */

  loadVisibility();

  // Chemin RELATIF : l'app est servie sous un sous-chemin nginx (/inventory-exp/),
  // un chemin absolu casserait l'acces via le proxy.
  fetch('api/stock')
    .then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    })
    .then(function (data) {
      state.groups = data.groups;
      // Les colonnes ne dependent que du jeu complet : calculees une fois ici,
      // l'en-tete n'est ensuite redessine que pour la fleche de tri.
      state.cols = buildColumns(data.place_groups, data.groups);
      renderCards(data.totals);
      renderToggles();
      render();
    })
    .catch(function (err) {
      console.error('Chargement du stock impossible :', err);
      tbody.innerHTML = '';
      var tr = document.createElement('tr');
      var cell = document.createElement('td');
      cell.colSpan = 9;
      cell.textContent = 'Erreur de chargement';
      tr.appendChild(cell);
      tbody.appendChild(tr);
    });

  searchInput.addEventListener('input', function () {
    state.filter = fold(searchInput.value.trim());
    render();
  });
})();
