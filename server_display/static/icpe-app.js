const icpeTbody = document.getElementById("icpe-tbody");

const categoryLabels = {
  flash_lt_0: "Point éclair < 0°C (H224)",
  flash_lt_55: "Point éclair < 55°C (H224/H225/H226)",
  very_toxic: "Très toxique (GHS06 + H300/H310/H330)",
  toxic: "Toxique (GHS06 + H301/H311/H331)",
  oxidizer: "Comburant (GHS03)",
  env_hazard: "Dangereux environnement (GHS09)",
  corrosive_irritant: "Corrosif, Irritant, Nocif (GHS05/GHS07)",
};

const categoryUnits = {
  flash_lt_0: { key: "volume_l", unit: "L" },
  flash_lt_55: { key: "volume_l", unit: "L" },
  very_toxic: { key: "mass_kg", unit: "kg" },
  toxic: { key: "mass_kg", unit: "kg" },
  oxidizer: { key: "mass_kg", unit: "kg" },
  env_hazard: { key: "mass_kg", unit: "kg" },
  corrosive_irritant: { key: "mass_kg", unit: "kg" },
};

const placeGroupLabels = {
  smpc_galvano: "SMPC / Galvano",
  solgel: "Sol-gel",
  chips: "Chips",
};

async function loadIcpeSummary() {
  try {
    const res = await fetch("api/icpe-summary-by-place");
    const data = await res.json();
    renderIcpeSummary(data.summary, data.place_groups);
  } catch (err) {
    console.error("Failed to load ICPE summary:", err);
    icpeTbody.innerHTML = '<tr><td colspan="5">Erreur de chargement</td></tr>';
  }
}

function renderIcpeSummary(summary, placeGroups) {
  icpeTbody.innerHTML = "";

  const categoryOrder = [
    "flash_lt_0",
    "flash_lt_55",
    "very_toxic",
    "toxic",
    "oxidizer",
    "env_hazard",
    "corrosive_irritant",
  ];

  categoryOrder.forEach((catKey) => {
    const catData = summary[catKey];
    if (!catData) return;

    const unitInfo = categoryUnits[catKey];
    const tr = document.createElement("tr");

    // Category label
    const tdLabel = document.createElement("td");
    tdLabel.textContent = categoryLabels[catKey];
    tdLabel.className = unitInfo.key === "volume_l" ? "category-volume" : "category-mass";
    tr.appendChild(tdLabel);

    // Place columns
    let total = 0;
    let totalCount = 0;
    placeGroups.forEach((pg) => {
      const td = document.createElement("td");
      td.style.textAlign = "right";
      const value = catData[pg]?.[unitInfo.key] || 0;
      const count = catData[pg]?.count || 0;
      total += value;
      totalCount += count;
      if (value > 0) {
        td.textContent = `${value.toFixed(2)} ${unitInfo.unit}`;
      } else {
        td.textContent = "-";
        td.style.color = "var(--muted)";
      }
      tr.appendChild(td);
    });

    // Total column
    const tdTotal = document.createElement("td");
    tdTotal.style.textAlign = "right";
    tdTotal.style.fontWeight = "600";
    if (total > 0) {
      tdTotal.textContent = `${total.toFixed(2)} ${unitInfo.unit}`;
    } else {
      tdTotal.textContent = "-";
      tdTotal.style.color = "var(--muted)";
    }
    tr.appendChild(tdTotal);

    if (totalCount > 0) tr.classList.add("highlight");
    icpeTbody.appendChild(tr);
  });
}

// Metrics elements
const metricRequests = document.getElementById("metric-requests");
const metricSearches = document.getElementById("metric-searches");
const metricSds = document.getElementById("metric-sds");
const metricIps = document.getElementById("metric-ips");
const metricToday = document.getElementById("metric-today");

function formatNumber(n) {
  return n.toLocaleString("fr-FR");
}

async function loadMetrics() {
  try {
    const res = await fetch("api/metrics/summary");
    const data = await res.json();

    // Calculate total requests
    let totalRequests = 0;
    (data.endpoints || []).forEach((e) => {
      totalRequests += e.total;
    });

    metricRequests.textContent = formatNumber(totalRequests);
    metricSearches.textContent = formatNumber(data.total_searches || 0);
    metricSds.textContent = formatNumber(data.total_sds_accesses || 0);
    metricIps.textContent = formatNumber(data.regular_users || 0);
    metricToday.textContent = formatNumber(data.unique_ips_today || 0);
  } catch (err) {
    console.error("Failed to load metrics:", err);
  }
}

loadIcpeSummary();
loadMetrics();
