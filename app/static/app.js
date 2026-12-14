const EDIT_ICON = `<svg class="w-4 h-4 inline-block" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M16.862 4.487l1.687-1.688a1.875 1.875 0 112.652 2.652L10.582 16.07a4.5 4.5 0 01-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 011.13-1.897l8.932-8.931z"/></svg>`;
const TRASH_ICON = `<svg class="w-4 h-4 inline-block" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 00-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 00-7.5 0"/></svg>`;

const fmtMoney = (n) =>
  new Intl.NumberFormat("uk-UA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n || 0) + " ₴";

let currentSpreadsheetId = null;
let currentPeriod = null;
let periodData = null;
let summaryData = null;
let allYearsData = null;
let budgetChart = null;
let shareChart = null;
let dailyChart = null;
let summaryChart = null;
let ayTrendChart = null;
let ayYearlyChart = null;
let catTrendChart = null;
let datePicker = null;
let nbuDatePicker = null;
let allSubcategories = [];
let nameHints = {};
let topNames = [];
let userPickedCategory = false;
let currentSheetIds = {};
let qrFixedAmount = true;
let lastQrSvg = "";
let lastQrUrl = "";

function updateOpenSheetLink() {
  const sid = currentSpreadsheetId || "1Birvf0w942Y7tSrDL6oqDQ_ggQZeYPNpHrGDOZu3N44";
  const gid = currentPeriod && currentSheetIds[currentPeriod] !== undefined ? currentSheetIds[currentPeriod] : null;
  el("openSheetLink").href =
    gid !== null
      ? `https://docs.google.com/spreadsheets/d/${encodeURIComponent(sid)}/edit#gid=${gid}`
      : `https://docs.google.com/spreadsheets/d/${encodeURIComponent(sid)}/edit`;
}

const sidQuery = () => (currentSpreadsheetId ? `?spreadsheet_id=${encodeURIComponent(currentSpreadsheetId)}` : "");

const el = (id) => document.getElementById(id);

function showToast(msg, isError = false) {
  const t = el("toast");
  t.textContent = msg;
  t.className = `fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-xl text-sm font-medium shadow-lg border ${
    isError
      ? "bg-rose-950 border-rose-700 text-rose-100"
      : "bg-emerald-950 border-emerald-700 text-emerald-100"
  }`;
  t.classList.remove("hidden");
  setTimeout(() => t.classList.add("hidden"), 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

async function init() {
  try {
    const [health, spList] = await Promise.all([api("/api/health"), api("/api/spreadsheets")]);

    const badge = el("modeBadge");
    if (health.mode === "live") {
      badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-emerald-400"></span> Live Google Sheets DB`;
      badge.className = "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-950 text-emerald-300 border border-emerald-800";
      el("demoBanner").classList.add("hidden");
    } else {
      badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-amber-400"></span> Demo Mode`;
      badge.className = "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-amber-950 text-amber-300 border border-amber-800";
      el("demoBanner").classList.remove("hidden");
    }

    const spSelect = el("spreadsheetSelect");
    spSelect.innerHTML = "";
    (spList.spreadsheets || []).forEach((s) => {
      spSelect.appendChild(new Option(`${s.year} · ${s.label}`, s.id));
    });
    if (spList.spreadsheets && spList.spreadsheets.length > 0) {
      currentSpreadsheetId = spList.spreadsheets[0].id;
      spSelect.value = currentSpreadsheetId;
    }

    await loadSpreadsheet();
  } catch (err) {
    showToast(`Помилка ініціалізації: ${err.message}`, true);
  }
}

async function loadSpreadsheet() {
  summaryData = null;
  allSubcategories = [];
  const [sheets, subRes] = await Promise.all([
    api(`/api/sheets${sidQuery()}`),
    api(`/api/subcategories${sidQuery()}`).catch(() => ({ subcategories: [] })),
  ]);
  allSubcategories = subRes.subcategories || [];
  nameHints = subRes.name_hints || {};
  topNames = subRes.top_names || [];
  currentSheetIds = sheets.sheet_ids || {};
  renderQuickAddChips();
  el("appTitle").textContent = sheets.title || "Personal Finances";

  const select = el("periodSelect");
  select.innerHTML = "";
  (sheets.periods || []).forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p.trim();
    select.appendChild(opt);
  });

  if (sheets.periods && sheets.periods.length > 0) {
    currentPeriod = sheets.periods[0];
    select.value = currentPeriod;
    await loadPeriod(currentPeriod);
  }
  if (!el("tab-summary").classList.contains("hidden")) {
    await loadSummary();
  }
}

async function loadPeriod(sheetName) {
  updateOpenSheetLink();
  periodData = await api(`/api/periods/${encodeURIComponent(sheetName)}${sidQuery()}`);
  renderPeriod();
}

async function loadSummary() {
  if (!summaryData) {
    summaryData = await api(`/api/summary${sidQuery()}`);
  }
  renderSummary();
}

async function loadAllYears() {
  if (!allYearsData) {
    allYearsData = await api("/api/analytics/all-years");
  }
  renderAllYears();
}

function renderPeriod() {
  const { totals, taxes, categories, transactions, period_label } = periodData;
  el("kpiBudget").textContent = fmtMoney(totals.budget);
  el("kpiPeriodLabel").textContent = `Період: ${period_label}`;
  el("kpiSpent").textContent = fmtMoney(totals.spent);
  const pct = totals.budget > 0 ? ((totals.spent / totals.budget) * 100).toFixed(1) : "0.0";
  el("kpiSpentPct").textContent = `${pct}% від бюджету`;

  el("kpiRemaining").textContent = fmtMoney(totals.remaining);
  el("kpiRemaining").className = `text-2xl font-bold mt-1 ${totals.remaining >= 0 ? "text-emerald-400" : "text-rose-400"}`;
  el("kpiTxCount").textContent = `Транзакцій: ${totals.tx_count}`;

  el("kpiTaxes").textContent = taxes.total_tax ? fmtMoney(taxes.total_tax) : "—";
  el("kpiUsd").textContent = taxes.usd_rate ? `Курс НБУ: ${taxes.usd_rate.toFixed(4)} ₴/$` : "Курс НБУ: —";

  // Populate category selects
  const catMap = Object.fromEntries(categories.map((c) => [c.code, c.name]));
  const filterSel = el("txCatFilter");
  const prevFilter = filterSel.value;
  filterSel.innerHTML = `<option value="">Усі категорії</option>`;
  const modalSel = el("txCode");
  modalSel.innerHTML = "";
  const trendSel = el("catTrendSelect");
  const prevTrend = trendSel.value;
  trendSel.innerHTML = "";

  categories.forEach((c) => {
    const o1 = new Option(`${c.code}. ${c.name}`, String(c.code));
    filterSel.appendChild(o1);
    const o2 = new Option(`${c.code}. ${c.name}`, String(c.code));
    modalSel.appendChild(o2);
    const o3 = new Option(`${c.code}. ${c.name}`, String(c.code));
    trendSel.appendChild(o3);
  });
  filterSel.value = prevFilter;
  if (prevTrend) trendSel.value = prevTrend;

  renderCategories(categories);
  renderTransactions(transactions, catMap);
  renderPeriodCharts(categories);
  renderDailyAndTopReports(transactions, catMap);
  renderBudgetAlerts(categories, totals, transactions);
}

function renderBudgetAlerts(categories, totals, transactions) {
  const box = el("budgetAlerts");
  const alerts = [];

  categories.forEach((c) => {
    const limit = c.budget + c.carryover;
    if (limit <= 0) return;
    const pct = Math.round((c.spent / limit) * 100);
    if (pct >= 100) {
      alerts.push({ type: "danger", text: `Перевищено: ${c.name} (${pct}%)` });
    } else if (pct >= 90) {
      alerts.push({ type: "warn", text: `Майже ліміт: ${c.name} (${pct}%)` });
    }
  });

  const byDay = {};
  transactions.forEach((t) => {
    const d = normalizeDateForInput(t.date);
    if (d) byDay[d] = (byDay[d] || 0) + (t.amount || 0);
  });
  const days = Object.keys(byDay).length;
  if (days > 0 && totals.budget > 0) {
    const avg = Object.values(byDay).reduce((a, b) => a + b, 0) / days;
    if (avg * 30 > totals.budget) {
      alerts.push({ type: "warn", text: `Темп витрат (${fmtMoney(avg * 30)}/30 дн.) перевищує бюджет` });
    }
  }

  box.innerHTML = "";
  if (alerts.length === 0) {
    box.classList.add("hidden");
    return;
  }
  alerts.forEach((a) => {
    const span = document.createElement("span");
    span.className =
      a.type === "danger"
        ? "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-rose-950/70 border border-rose-800 text-rose-200"
        : "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-amber-950/70 border border-amber-800 text-amber-200";
    span.textContent = a.text;
    box.appendChild(span);
  });
  box.classList.remove("hidden");
}

function renderQuickAddChips() {
  const box = el("quickAddChips");
  box.innerHTML = "";
  const chips = topNames.slice(0, 6);
  if (chips.length === 0) {
    box.classList.add("hidden");
    return;
  }
  const lbl = document.createElement("span");
  lbl.className = "text-[11px] text-slate-500 mr-1";
  lbl.textContent = "Швидко:";
  box.appendChild(lbl);

  chips.forEach((item) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "px-2.5 py-1 rounded-full text-xs bg-slate-800 hover:bg-emerald-900/50 border border-slate-700 hover:border-emerald-700 text-slate-200 transition";
    btn.textContent = `+ ${item.name}`;
    btn.addEventListener("click", () => {
      openModal();
      el("txName").value = item.name;
      el("txCode").value = String(item.code);
      userPickedCategory = true;
      populateSubcategories(item.code, item.subcategory || "");
      el("txAmount").focus();
    });
    box.appendChild(btn);
  });
  box.classList.remove("hidden");
}

function renderCategories(categories) {
  const body = el("categoriesBody");
  const cards = el("categoriesCards");
  body.innerHTML = "";
  cards.innerHTML = "";
  categories.forEach((c) => {
    const limit = c.budget + c.carryover;
    const pct = limit > 0 ? Math.min(100, (c.spent / limit) * 100) : c.spent > 0 ? 100 : 0;
    const barColor = pct >= 100 ? "bg-rose-500" : pct >= 80 ? "bg-amber-500" : "bg-emerald-500";
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";
    tr.innerHTML = `
      <td class="px-4 py-2.5 text-slate-400 font-mono">${c.code}</td>
      <td class="px-4 py-2.5 font-medium text-slate-100">
        ${escapeHtml(c.name)}
        ${c.comment ? `<div class="text-xs text-slate-500">${escapeHtml(c.comment)}</div>` : ""}
      </td>
      <td class="px-4 py-2.5 text-right">
        <button class="edit-budget-btn text-sky-400 hover:text-sky-300 underline decoration-dotted" data-row="${c.row}" data-budget="${c.budget}" data-formula="${escapeHtml(c.budget_formula || "")}" data-carryover="${c.carryover}" data-comment="${escapeHtml(c.comment || "")}" data-name="${escapeHtml(c.name)}">
          ${fmtMoney(c.budget)}
        </button>
      </td>
      <td class="px-4 py-2.5 text-right text-slate-200">${fmtMoney(c.spent)}</td>
      <td class="px-4 py-2.5 text-right font-medium ${c.remaining >= 0 ? "text-emerald-400" : "text-rose-400"}">${fmtMoney(c.remaining)}</td>
      <td class="px-4 py-2.5">
        <div class="w-full bg-slate-800 rounded-full h-2 overflow-hidden">
          <div class="${barColor} h-2 rounded-full" style="width: ${pct.toFixed(1)}%"></div>
        </div>
      </td>
    `;
    body.appendChild(tr);

    const card = document.createElement("div");
    card.className = "p-3.5 space-y-2";
    card.innerHTML = `
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <div class="font-medium text-sm text-slate-100 truncate">${c.code}. ${escapeHtml(c.name)}</div>
          ${c.comment ? `<div class="text-xs text-slate-500 truncate">${escapeHtml(c.comment)}</div>` : ""}
        </div>
        <div class="text-right shrink-0">
          <div class="text-sm font-semibold ${c.remaining >= 0 ? "text-emerald-400" : "text-rose-400"}">${fmtMoney(c.remaining)}</div>
          <div class="text-[11px] text-slate-500">залишок</div>
        </div>
      </div>
      <div class="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
        <div class="${barColor} h-1.5 rounded-full" style="width: ${pct.toFixed(1)}%"></div>
      </div>
      <div class="flex items-center justify-between text-xs text-slate-400">
        <span>Витрачено: <strong class="text-slate-200">${fmtMoney(c.spent)}</strong></span>
        <button class="edit-budget-btn text-sky-400 underline decoration-dotted" data-row="${c.row}" data-budget="${c.budget}" data-formula="${escapeHtml(c.budget_formula || "")}" data-carryover="${c.carryover}" data-comment="${escapeHtml(c.comment || "")}" data-name="${escapeHtml(c.name)}">
          Бюджет: ${fmtMoney(c.budget)}
        </button>
      </div>
    `;
    cards.appendChild(card);
  });

  document.querySelectorAll(".edit-budget-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openBudgetModal(
        Number(btn.dataset.row),
        btn.dataset.name,
        btn.dataset.formula || btn.dataset.budget,
        btn.dataset.carryover || "0",
        btn.dataset.comment || ""
      );
    });
  });
}

function evalFormulaPreview(raw) {
  const s = String(raw || "").trim().replace(/^=/, "").replace(/\s+/g, "").replace(/,/g, ".");
  if (!s || !/^[0-9+\-*/().]+$/.test(s)) return null;
  try {
    const val = Function(`"use strict"; return (${s});`)();
    return typeof val === "number" && Number.isFinite(val) ? val : null;
  } catch {
    return null;
  }
}

function updateBudgetPreview() {
  const val = evalFormulaPreview(el("budgetInput").value);
  const p = el("budgetPreview");
  if (val === null || val < 0) {
    p.textContent = "Некоректний вираз (дозволено цифри та + - * / ( ))";
    p.className = "text-xs text-rose-400";
  } else {
    p.textContent = `Разом: ${fmtMoney(val)}`;
    p.className = "text-xs text-emerald-400 font-medium";
  }
}

function openBudgetModal(row, name, initialVal, carryover = "0", comment = "") {
  el("budgetModalTitle").textContent = `Бюджет: ${name}`;
  el("budgetRow").value = String(row);
  el("budgetInput").value = initialVal;
  el("budgetCarryover").value = carryover;
  el("budgetComment").value = comment;
  updateBudgetPreview();
  el("budgetModal").classList.remove("hidden");
  el("budgetInput").focus();
}

function closeBudgetModal() {
  el("budgetModal").classList.add("hidden");
}

el("budgetInput").addEventListener("input", updateBudgetPreview);
el("closeBudgetBtn").addEventListener("click", closeBudgetModal);
el("cancelBudgetBtn").addEventListener("click", closeBudgetModal);
el("budgetForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const row = Number(el("budgetRow").value);
  const raw = el("budgetInput").value.trim();
  const preview = evalFormulaPreview(raw);
  if (preview === null || preview < 0) {
    showToast("Некоректна формула бюджету", true);
    return;
  }
  const carryRaw = el("budgetCarryover").value.trim();
  try {
    await api(`/api/periods/${encodeURIComponent(currentPeriod)}/categories/${row}${sidQuery()}`, {
      method: "PATCH",
      body: JSON.stringify({
        budget: raw,
        carryover: carryRaw === "" ? 0 : carryRaw,
        comment: el("budgetComment").value,
      }),
    });
    closeBudgetModal();
    showToast("Бюджет оновлено в Google Sheets");
    await loadPeriod(currentPeriod);
  } catch (err) {
    showToast(err.message, true);
  }
});

function renderTransactions(transactions, catMap) {
  const q = el("txSearch").value.trim().toLowerCase();
  const catFilter = el("txCatFilter").value;
  const filtered = transactions
    .filter((t) => (!q || t.name.toLowerCase().includes(q) || (t.subcategory || "").toLowerCase().includes(q)))
    .filter((t) => (!catFilter || String(t.code) === catFilter))
    .slice()
    .reverse();

  const body = el("transactionsBody");
  const cards = el("transactionsCards");
  body.innerHTML = "";
  cards.innerHTML = "";

  if (filtered.length === 0) {
    body.innerHTML = `<tr><td colspan="7" class="px-4 py-6 text-center text-slate-500">Транзакцій не знайдено</td></tr>`;
    cards.innerHTML = `<div class="p-6 text-center text-sm text-slate-500">Транзакцій не знайдено</div>`;
    return;
  }

  filtered.forEach((t) => {
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";
    tr.innerHTML = `
      <td class="px-4 py-2.5 text-slate-500 font-mono">${t.num}</td>
      <td class="px-4 py-2.5 text-slate-300 whitespace-nowrap">${escapeHtml(t.date)}</td>
      <td class="px-4 py-2.5 font-medium text-white">${escapeHtml(t.name)}</td>
      <td class="px-4 py-2.5">
        <span class="px-2 py-0.5 rounded-md text-xs bg-slate-800 text-slate-300">${t.code}. ${escapeHtml(catMap[t.code] || "")}</span>
      </td>
      <td class="px-4 py-2.5 text-xs text-slate-400 max-w-xs truncate">${escapeHtml(t.subcategory || "")}</td>
      <td class="px-4 py-2.5 text-right font-semibold text-rose-300 whitespace-nowrap">${fmtMoney(t.amount)}</td>
      <td class="px-4 py-2.5 text-right whitespace-nowrap space-x-2">
        <button class="edit-tx text-sky-400 hover:text-sky-300 p-1 rounded hover:bg-slate-800 transition" data-row="${t.row}" title="Редагувати" aria-label="Редагувати">${EDIT_ICON}</button>
        <button class="del-tx text-rose-400 hover:text-rose-300 p-1 rounded hover:bg-slate-800 transition" data-row="${t.row}" data-name="${escapeHtml(t.name)}" title="Видалити" aria-label="Видалити">${TRASH_ICON}</button>
      </td>
    `;
    body.appendChild(tr);

    const card = document.createElement("div");
    card.className = "p-3.5 space-y-2";
    card.innerHTML = `
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <div class="font-medium text-sm text-white truncate">${escapeHtml(t.name)}</div>
          <div class="text-xs text-slate-400 mt-0.5">${escapeHtml(t.date)} · <span class="text-slate-300">${t.code}. ${escapeHtml(catMap[t.code] || "")}</span></div>
          ${t.subcategory ? `<div class="text-[11px] text-slate-500 truncate mt-0.5">${escapeHtml(t.subcategory)}</div>` : ""}
        </div>
        <div class="text-right shrink-0">
          <div class="text-sm font-semibold text-rose-300">${fmtMoney(t.amount)}</div>
          <div class="mt-1.5 flex items-center justify-end gap-2">
            <button class="edit-tx text-sky-400 hover:text-sky-300 p-1.5 rounded-lg bg-slate-800/70" data-row="${t.row}" title="Редагувати" aria-label="Редагувати">${EDIT_ICON}</button>
            <button class="del-tx text-rose-400 hover:text-rose-300 p-1.5 rounded-lg bg-slate-800/70" data-row="${t.row}" data-name="${escapeHtml(t.name)}" title="Видалити" aria-label="Видалити">${TRASH_ICON}</button>
          </div>
        </div>
      </div>
    `;
    cards.appendChild(card);
  });

  document.querySelectorAll(".edit-tx").forEach((btn) => {
    btn.addEventListener("click", () => {
      const row = Number(btn.dataset.row);
      const tx = periodData.transactions.find((x) => x.row === row);
      if (tx) openModal(tx);
    });
  });

  document.querySelectorAll(".del-tx").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const row = Number(btn.dataset.row);
      const name = btn.dataset.name;
      if (!confirm(`Видалити транзакцію "${name}"?`)) return;
      try {
        await api(`/api/periods/${encodeURIComponent(currentPeriod)}/transactions/${row}${sidQuery()}`, { method: "DELETE" });
        showToast("Транзакцію видалено з Google Sheets");
        await loadPeriod(currentPeriod);
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

function renderPeriodCharts(categories) {
  const active = categories.filter((c) => c.budget > 0 || c.spent > 0);
  const labels = active.map((c) => c.name);
  const budgets = active.map((c) => c.budget);
  const spent = active.map((c) => c.spent);

  if (budgetChart) budgetChart.destroy();
  budgetChart = new Chart(el("budgetChart"), {
    type: "bar",
    data: {
      labels,
      datasets: [
        { label: "Бюджет", data: budgets, backgroundColor: "rgba(56, 189, 248, 0.5)", borderRadius: 4 },
        { label: "Витрачено", data: spent, backgroundColor: "rgba(244, 63, 94, 0.75)", borderRadius: 4 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8", maxRotation: 35 }, grid: { color: "rgba(148,163,184,0.1)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" } },
      },
    },
  });

  const nonZero = active.filter((c) => c.spent > 0);
  if (shareChart) shareChart.destroy();
  shareChart = new Chart(el("shareChart"), {
    type: "doughnut",
    data: {
      labels: nonZero.map((c) => c.name),
      datasets: [
        {
          data: nonZero.map((c) => c.spent),
          backgroundColor: [
            "#10b981", "#3b82f6", "#f59e0b", "#ef4444", "#8b5cf6",
            "#ec4899", "#06b6d4", "#84cc16", "#f97316", "#6366f1", "#14b8a6",
          ],
          borderWidth: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { color: "#cbd5e1", boxWidth: 10, font: { size: 11 } } } },
    },
  });
}

function renderDailyAndTopReports(transactions, catMap) {
  const byDay = {};
  transactions.forEach((t) => {
    const d = normalizeDateForInput(t.date);
    if (!d) return;
    byDay[d] = (byDay[d] || 0) + (t.amount || 0);
  });
  const days = Object.keys(byDay).sort();
  const dayVals = days.map((d) => Number(byDay[d].toFixed(2)));
  const avgDay = days.length > 0 ? dayVals.reduce((a, b) => a + b, 0) / days.length : 0;
  el("dailyAvgLabel").textContent = `Середнє/день: ${fmtMoney(avgDay)}`;
  const forecast = avgDay * 30;
  el("burnForecastLabel").textContent = avgDay > 0 ? `Прогноз (30 дн.): ${fmtMoney(forecast)}` : "";

  if (dailyChart) dailyChart.destroy();
  dailyChart = new Chart(el("dailyChart"), {
    type: "bar",
    data: {
      labels: days.map((d) => d.slice(5).split("-").reverse().join(".")),
      datasets: [
        {
          label: "Витрати за день (₴)",
          data: dayVals,
          backgroundColor: "rgba(16, 185, 129, 0.75)",
          borderRadius: 4,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#94a3b8", maxRotation: 45 }, grid: { color: "rgba(148,163,184,0.08)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
      },
    },
  });

  const top5 = transactions
    .slice()
    .sort((a, b) => (b.amount || 0) - (a.amount || 0))
    .slice(0, 5);
  const list = el("topExpensesList");
  list.innerHTML = "";
  if (top5.length === 0) {
    list.innerHTML = `<div class="text-xs text-slate-500 py-4 text-center">Немає транзакцій</div>`;
    return;
  }
  top5.forEach((t, i) => {
    const row = document.createElement("div");
    row.className = "flex items-center justify-between gap-2 bg-slate-950/60 border border-slate-800/80 rounded-xl px-3 py-2";
    row.innerHTML = `
      <div class="flex items-center gap-2.5 min-w-0">
        <span class="w-5 h-5 rounded-full bg-slate-800 text-slate-300 text-xs font-bold flex items-center justify-center shrink-0">${i + 1}</span>
        <div class="min-w-0">
          <div class="text-sm font-medium text-white truncate">${escapeHtml(t.name)}</div>
          <div class="text-[11px] text-slate-400 truncate">${escapeHtml(catMap[t.code] || "")} · ${escapeHtml(t.date)}</div>
        </div>
      </div>
      <div class="text-sm font-semibold text-rose-300 shrink-0">${fmtMoney(t.amount)}</div>
    `;
    list.appendChild(row);
  });
}

function renderSummary() {
  el("summaryTitle").textContent = summaryData.title || "Зведена аналітика 2026";
  const months = summaryData.months || [];

  const body = el("summaryBody");
  body.innerHTML = "";
  months.forEach((m) => {
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";
    tr.innerHTML = `
      <td class="px-4 py-2.5 font-medium text-white">${escapeHtml(m.period)}</td>
      <td class="px-4 py-2.5 text-right text-slate-300">${m.tx_count}</td>
      <td class="px-4 py-2.5 text-right text-sky-300">${fmtMoney(m.budget)}</td>
      <td class="px-4 py-2.5 text-right text-rose-300">${fmtMoney(m.spent)}</td>
      <td class="px-4 py-2.5 text-right font-semibold ${m.balance >= 0 ? "text-emerald-400" : "text-rose-400"}">${fmtMoney(m.balance)}</td>
      <td class="px-4 py-2.5 text-right text-slate-300">${fmtMoney(m.taxes)}</td>
      <td class="px-4 py-2.5 text-right text-slate-400">${m.usd_rate ? m.usd_rate.toFixed(4) : "—"}</td>
    `;
    body.appendChild(tr);
  });

  if (summaryChart) summaryChart.destroy();
  summaryChart = new Chart(el("summaryChart"), {
    type: "bar",
    data: {
      labels: months.map((m) => m.period),
      datasets: [
        { label: "Бюджет", data: months.map((m) => m.budget), backgroundColor: "rgba(16, 185, 129, 0.65)", borderRadius: 4 },
        { label: "Витрати", data: months.map((m) => m.spent), backgroundColor: "rgba(244, 63, 94, 0.75)", borderRadius: 4 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" } },
      },
    },
  });
}

function normalizeDateForInput(d) {
  if (!d) return new Date().toISOString().slice(0, 10);
  const m = String(d).trim().match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
  if (m) return `${m[3]}-${m[2]}-${m[1]}`;
  return String(d).trim();
}

function populateSubcategories(selectedCode, currentSub = "") {
  const sel = el("txSubcategorySelect");
  const txs = (periodData && periodData.transactions) || [];
  const matching = [];
  const others = [];
  const seen = new Set();

  const addItem = (sub, code) => {
    const s = (sub || "").trim();
    if (!s || seen.has(s)) return;
    seen.add(s);
    if (String(code) === String(selectedCode)) matching.push(s);
    else others.push(s);
  };

  txs.forEach((t) => addItem(t.subcategory, t.code));
  allSubcategories.forEach((item) => addItem(item.subcategory, item.code));

  sel.innerHTML = "";
  sel.appendChild(new Option("— Без підкатегорії —", ""));
  matching.forEach((s) => sel.appendChild(new Option(s, s)));
  others.forEach((s) => sel.appendChild(new Option(s, s)));
  sel.appendChild(new Option("✎ Ввести свою...", "__custom__"));

  if (!currentSub) {
    sel.value = "";
    el("txSubcategory").value = "";
  } else if (seen.has(currentSub)) {
    sel.value = currentSub;
    el("txSubcategory").value = currentSub;
  } else {
    sel.value = "__custom__";
    el("txSubcategory").value = currentSub;
  }
}

function updateTxAmountPreview() {
  const raw = el("txAmount").value.trim();
  const p = el("txAmountPreview");
  if (!raw) {
    p.textContent = "";
    return;
  }
  const val = evalFormulaPreview(raw);
  if (val === null || val <= 0) {
    p.textContent = "Некоректна сума або формула";
    p.className = "text-[11px] text-rose-400 mt-1";
  } else {
    p.textContent = `Разом: ${fmtMoney(val)}`;
    p.className = "text-[11px] text-emerald-400 mt-1";
  }
}

function renderNameSuggestions(query) {
  const box = el("txNameSuggestions");
  const q = (query || "").trim().toLowerCase();
  if (!q) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const matches = topNames.filter((item) => item.name.toLowerCase().includes(q)).slice(0, 7);
  if (matches.length === 0) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const catMap = Object.fromEntries(((periodData && periodData.categories) || []).map((c) => [c.code, c.name]));
  box.innerHTML = "";
  matches.forEach((item) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "w-full text-left px-3 py-2 hover:bg-slate-800 flex items-center justify-between gap-2 text-sm";
    btn.innerHTML = `
      <span class="text-white font-medium truncate">${escapeHtml(item.name)}</span>
      <span class="text-[11px] text-slate-400 shrink-0">${escapeHtml(catMap[item.code] || "")}</span>
    `;
    btn.addEventListener("mousedown", (e) => {
      e.preventDefault();
      el("txName").value = item.name;
      el("txCode").value = String(item.code);
      userPickedCategory = true;
      populateSubcategories(item.code, item.subcategory || "");
      box.classList.add("hidden");
      el("txAmount").focus();
    });
    box.appendChild(btn);
  });
  box.classList.remove("hidden");
}

function openModal(tx = null) {
  userPickedCategory = Boolean(tx);
  el("txModalTitle").textContent = tx ? "Редагувати витрату" : "Нова витрата";
  el("txRow").value = tx ? tx.row : "";
  el("txName").value = tx ? tx.name : "";
  el("txNameSuggestions").classList.add("hidden");
  el("txCode").value = tx ? String(tx.code) : "4";
  el("txAmount").value = tx ? (tx.amount_formula || tx.amount) : "";
  const dateStr = normalizeDateForInput(tx ? tx.date : localStorage.getItem("pf_last_expense_date"));
  if (datePicker) {
    datePicker.setDate(dateStr);
  } else {
    el("txDate").value = dateStr;
  }
  populateSubcategories(el("txCode").value, tx ? tx.subcategory || "" : "");
  updateTxAmountPreview();
  el("txModal").classList.remove("hidden");
}

function closeModal() {
  el("txModal").classList.add("hidden");
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Event listeners
el("spreadsheetSelect").addEventListener("change", async (e) => {
  currentSpreadsheetId = e.target.value;
  await loadSpreadsheet();
});

el("periodSelect").addEventListener("change", async (e) => {
  currentPeriod = e.target.value;
  await loadPeriod(currentPeriod);
});

el("syncSummaryBtn").addEventListener("click", async () => {
  try {
    const res = await api(`/api/summary/sync${sidQuery()}`, { method: "POST" });
    summaryData = null;
    await loadSummary();
    showToast(`Оновлено аркуш "${res.summary_sheet}"`);
  } catch (err) {
    showToast(err.message, true);
  }
});

  el("refreshBtn").addEventListener("click", async () => {
  await api("/api/cache/refresh", { method: "POST" });
  summaryData = null;
  allYearsData = null;
  if (currentPeriod) await loadPeriod(currentPeriod);
  if (!el("tab-summary").classList.contains("hidden")) await loadSummary();
  if (!el("tab-all-years").classList.contains("hidden")) await loadAllYears();
  showToast("Дані синхронізовано з Google Sheets");
});

el("addTxBtn").addEventListener("click", () => openModal());
el("fabAddBtn").addEventListener("click", () => openModal());
el("closeModalBtn").addEventListener("click", closeModal);

// Edit Taxes modal
function updateTaxPreview() {
  const usd = Number(el("taxIncomeUsd").value) || 0;
  const rate = Number(el("taxUsdRate").value) || 0;
  const esv = Number(el("taxEsv").value) || 0;
  const church = Number(el("taxChurch").value) || 0;
  const ep = usd * rate * 0.05;
  const vz = usd * rate * 0.01;
  const total = ep + vz + esv + church;
  el("taxPreview").textContent = `ЄП (5%): ${fmtMoney(ep)} · ВЗ (1%): ${fmtMoney(vz)} · Разом: ${fmtMoney(total)}`;
}

el("editTaxesCard").addEventListener("click", () => {
  if (!periodData) return;
  const tx = periodData.taxes || {};
  el("taxIncomeUsd").value = tx.income_usd || 0;
  el("taxUsdRate").value = tx.usd_rate || 0;
  el("taxEsv").value = tx.esv || 0;
  el("taxChurch").value = tx.church_tax || 0;
  if (nbuDatePicker) nbuDatePicker.setDate(new Date(), true);
  updateTaxPreview();
  el("taxesModal").classList.remove("hidden");
});
el("fetchNbuBtn").addEventListener("click", async () => {
  try {
    const d = el("taxNbuDate").value;
    const res = await api(`/api/nbu-rate${d ? `?date=${encodeURIComponent(d)}` : ""}`);
    el("taxUsdRate").value = res.rate;
    updateTaxPreview();
    showToast(`Курс НБУ на ${res.exchangedate || d}: ${res.rate} ₴/$`);
  } catch (err) {
    showToast(err.message, true);
  }
});
["taxIncomeUsd", "taxUsdRate", "taxEsv", "taxChurch"].forEach((id) =>
  el(id).addEventListener("input", updateTaxPreview)
);
el("closeTaxesBtn").addEventListener("click", () => el("taxesModal").classList.add("hidden"));
el("cancelTaxesBtn").addEventListener("click", () => el("taxesModal").classList.add("hidden"));
el("taxesForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api(`/api/periods/${encodeURIComponent(currentPeriod)}/taxes${sidQuery()}`, {
      method: "PATCH",
      body: JSON.stringify({
        income_usd: Number(el("taxIncomeUsd").value) || 0,
        usd_rate: Number(el("taxUsdRate").value) || 0,
        esv: Number(el("taxEsv").value) || 0,
        church_tax: Number(el("taxChurch").value) || 0,
      }),
    });
    el("taxesModal").classList.add("hidden");
    showToast("Податки оновлено в Google Sheets");
    await loadPeriod(currentPeriod);
  } catch (err) {
    showToast(err.message, true);
  }
});

// New Period Sheet modal
el("addSheetBtn").addEventListener("click", () => {
  const tplSel = el("nsTemplate");
  tplSel.innerHTML = "";
  Array.from(el("periodSelect").options).forEach((o) => {
    tplSel.appendChild(new Option(o.textContent, o.value));
  });
  if (currentPeriod) tplSel.value = currentPeriod;
  el("nsTitle").value = "";
  el("nsLabel").value = "";
  el("nsCarryover").checked = false;
  el("newSheetModal").classList.remove("hidden");
});
el("closeNewSheetBtn").addEventListener("click", () => el("newSheetModal").classList.add("hidden"));
el("cancelNewSheetBtn").addEventListener("click", () => el("newSheetModal").classList.add("hidden"));
el("newSheetForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await api(`/api/periods${sidQuery()}`, {
      method: "POST",
      body: JSON.stringify({
        new_title: el("nsTitle").value.trim(),
        period_label: el("nsLabel").value.trim(),
        template_sheet: el("nsTemplate").value || null,
        copy_carryover: el("nsCarryover").checked,
      }),
    });
    el("newSheetModal").classList.add("hidden");
    showToast(`Створено аркуш "${res.sheet}"`);
    await loadSpreadsheet();
    el("periodSelect").value = res.sheet;
    currentPeriod = res.sheet;
    await loadPeriod(currentPeriod);
  } catch (err) {
    showToast(err.message, true);
  }
});

// Add Spreadsheet File modal
el("addFileBtn").addEventListener("click", () => {
  el("nfUrl").value = "";
  el("nfYear").value = "";
  el("nfLabel").value = "";
  el("newFileModal").classList.remove("hidden");
});
el("closeNewFileBtn").addEventListener("click", () => el("newFileModal").classList.add("hidden"));
el("cancelNewFileBtn").addEventListener("click", () => el("newFileModal").classList.add("hidden"));
el("newFileForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await api("/api/spreadsheets", {
      method: "POST",
      body: JSON.stringify({
        url_or_id: el("nfUrl").value.trim(),
        year: el("nfYear").value.trim(),
        label: el("nfLabel").value.trim(),
      }),
    });
    el("newFileModal").classList.add("hidden");
    const spSelect = el("spreadsheetSelect");
    spSelect.innerHTML = "";
    (res.spreadsheets || []).forEach((s) => {
      spSelect.appendChild(new Option(`${s.year} · ${s.label}`, s.id));
    });
    currentSpreadsheetId = res.spreadsheets[0].id;
    spSelect.value = currentSpreadsheetId;
    allYearsData = null;
    showToast("Файл Google Sheets підключено");
    await loadSpreadsheet();
  } catch (err) {
    showToast(err.message, true);
  }
});
el("cancelModalBtn").addEventListener("click", closeModal);

el("txSearch").addEventListener("input", () => {
  if (!periodData) return;
  const catMap = Object.fromEntries(periodData.categories.map((c) => [c.code, c.name]));
  renderTransactions(periodData.transactions, catMap);
});

el("txCatFilter").addEventListener("change", () => {
  if (!periodData) return;
  const catMap = Object.fromEntries(periodData.categories.map((c) => [c.code, c.name]));
  renderTransactions(periodData.transactions, catMap);
});

el("txAmount").addEventListener("input", updateTxAmountPreview);
el("txDate").addEventListener("change", () => {
  if (el("txDate").value) {
    localStorage.setItem("pf_last_expense_date", el("txDate").value);
  }
});
el("txNextDayBtn").addEventListener("click", () => {
  const date = new Date(`${el("txDate").value}T12:00:00`);
  if (Number.isNaN(date.getTime())) {
    showToast("Оберіть дату", true);
    return;
  }
  date.setDate(date.getDate() + 1);
  const dateStr = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  if (datePicker) {
    datePicker.setDate(dateStr, true);
  } else {
    el("txDate").value = dateStr;
    el("txDate").dispatchEvent(new Event("change", { bubbles: true }));
  }
});
el("txName").addEventListener("input", () => {
  const q = el("txName").value.trim().toLowerCase();
  renderNameSuggestions(q);
  if (el("txRow").value || userPickedCategory || q.length < 2) return;
  let match = nameHints[q];
  if (!match) {
    const key = Object.keys(nameHints).find((k) => k.includes(q) || q.includes(k));
    if (key) match = nameHints[key];
  }
  if (match && match.code) {
    el("txCode").value = String(match.code);
    populateSubcategories(el("txCode").value, match.subcategory || "");
  }
});
el("txName").addEventListener("blur", () => {
  setTimeout(() => el("txNameSuggestions").classList.add("hidden"), 150);
});
el("txCode").addEventListener("change", () => {
  userPickedCategory = true;
  populateSubcategories(el("txCode").value, el("txSubcategory").value.trim());
});
el("txSubcategorySelect").addEventListener("change", () => {
  const v = el("txSubcategorySelect").value;
  if (v === "__custom__") {
    el("txSubcategory").value = "";
    el("txSubcategory").focus();
  } else {
    el("txSubcategory").value = v;
  }
});
el("txSubcategory").addEventListener("input", () => {
  const v = el("txSubcategory").value;
  const sel = el("txSubcategorySelect");
  const hasOpt = Array.from(sel.options).some((o) => o.value === v && v !== "__custom__");
  sel.value = hasOpt ? v : (v ? "__custom__" : "");
});

el("txForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const row = el("txRow").value;
  const rawAmt = el("txAmount").value.trim();
  const preview = evalFormulaPreview(rawAmt);
  if (preview === null || preview <= 0) {
    showToast("Некоректна сума або формула", true);
    return;
  }
  const payload = {
    name: el("txName").value.trim(),
    code: Number(el("txCode").value),
    amount: rawAmt,
    date: el("txDate").value,
    subcategory: el("txSubcategory").value.trim(),
  };

  try {
    if (row) {
      await api(`/api/periods/${encodeURIComponent(currentPeriod)}/transactions/${row}${sidQuery()}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      showToast("Транзакцію оновлено в Google Sheets");
    } else {
      await api(`/api/periods/${encodeURIComponent(currentPeriod)}/transactions${sidQuery()}`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showToast("Витрату записано в Google Sheets");
    }
    closeModal();
    await loadPeriod(currentPeriod);
  } catch (err) {
    showToast(err.message, true);
  }
});

async function activateTab(tab) {
  const valid = ["period", "summary", "all-years", "qr"];
  const target = valid.includes(tab) ? tab : "period";
  localStorage.setItem("pf_active_tab", target);
  if (window.location.hash !== `#tab=${target}`) {
    history.replaceState(null, "", `#tab=${target}`);
  }
  document.querySelectorAll(".tab-btn").forEach((b) => {
    const active = b.dataset.tab === target;
    b.className = `tab-btn px-3 sm:px-4 py-2.5 text-sm font-medium border-b-2 ${
      active ? "border-emerald-500 text-emerald-400" : "border-transparent text-slate-400 hover:text-slate-200"
    } shrink-0`;
  });
  el("tab-period").classList.toggle("hidden", target !== "period");
  el("tab-summary").classList.toggle("hidden", target !== "summary");
  el("tab-all-years").classList.toggle("hidden", target !== "all-years");
  el("tab-qr").classList.toggle("hidden", target !== "qr");
  if (target === "summary") await loadSummary();
  if (target === "all-years") {
    await loadAllYears();
    if (el("catTrendSelect").value) await loadCategoryTrend(el("catTrendSelect").value);
  }
  if (target === "qr") await loadQrRecords();
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => activateTab(btn.dataset.tab));
});

function renderAllYears() {
  const { kpis, years, timeline } = allYearsData;
  el("ayTotalSpent").textContent = fmtMoney(kpis.total_spent);
  el("ayMonthsCount").textContent = `Періодів: ${kpis.months_count}`;
  el("ayAvgMonthly").textContent = fmtMoney(kpis.avg_monthly_spent);
  el("ayTotalTx").textContent = `Всього транзакцій: ${kpis.tx_count}`;
  el("ayMaxSpent").textContent = kpis.max_month ? fmtMoney(kpis.max_month.spent) : "—";
  el("ayMaxPeriod").textContent = kpis.max_month ? `${kpis.max_month.year} · ${kpis.max_month.period}` : "—";
  el("ayMinSpent").textContent = kpis.min_month ? fmtMoney(kpis.min_month.spent) : "—";
  el("ayMinPeriod").textContent = kpis.min_month ? `${kpis.min_month.year} · ${kpis.min_month.period}` : "—";

  const yBody = el("ayYearsBody");
  yBody.innerHTML = "";
  years.forEach((y) => {
    const yoy = y.yoy_avg_pct;
    const yoyHtml =
      yoy === null
        ? `<span class="text-slate-500">—</span>`
        : `<span class="${yoy >= 0 ? "text-rose-400" : "text-emerald-400"} font-semibold">${yoy >= 0 ? "+" : ""}${yoy}%</span>`;
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";
    tr.innerHTML = `
      <td class="px-4 py-2.5 font-medium text-white">${escapeHtml(y.year)} · ${escapeHtml(y.label)}</td>
      <td class="px-4 py-2.5 text-right text-slate-300">${y.months_count}</td>
      <td class="px-4 py-2.5 text-right text-slate-300">${y.tx_count}</td>
      <td class="px-4 py-2.5 text-right text-sky-300">${fmtMoney(y.total_budget)}</td>
      <td class="px-4 py-2.5 text-right text-rose-300">${fmtMoney(y.total_spent)}</td>
      <td class="px-4 py-2.5 text-right font-semibold text-white">${fmtMoney(y.avg_monthly_spent)}</td>
      <td class="px-4 py-2.5 text-right">${yoyHtml}</td>
    `;
    yBody.appendChild(tr);
  });

  const tBody = el("ayTimelineBody");
  tBody.innerHTML = "";
  timeline.slice().reverse().forEach((m) => {
    const diffHtml =
      m.mom_diff === null
        ? `<span class="text-slate-500">—</span>`
        : `<span class="${m.mom_diff >= 0 ? "text-rose-400" : "text-emerald-400"}">${m.mom_diff >= 0 ? "+" : ""}${fmtMoney(m.mom_diff)}</span>`;
    const pctHtml =
      m.mom_pct === null
        ? `<span class="text-slate-500">—</span>`
        : `<span class="${m.mom_pct >= 0 ? "text-rose-400" : "text-emerald-400"} font-semibold">${m.mom_pct >= 0 ? "+" : ""}${m.mom_pct}%</span>`;
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";
    tr.innerHTML = `
      <td class="px-4 py-2.5 text-slate-400 font-mono">${escapeHtml(m.year)}</td>
      <td class="px-4 py-2.5 font-medium text-white">${escapeHtml(m.period)}</td>
      <td class="px-4 py-2.5 text-right text-rose-300 font-semibold">${fmtMoney(m.spent)}</td>
      <td class="px-4 py-2.5 text-right text-sky-300">${fmtMoney(m.rolling_3m)}</td>
      <td class="px-4 py-2.5 text-right">${diffHtml}</td>
      <td class="px-4 py-2.5 text-right">${pctHtml}</td>
      <td class="px-4 py-2.5 text-right text-slate-300">${m.spent_usd ? "$" + m.spent_usd.toFixed(0) : "—"}</td>
    `;
    tBody.appendChild(tr);
  });

  if (ayTrendChart) ayTrendChart.destroy();
  ayTrendChart = new Chart(el("ayTrendChart"), {
    type: "line",
    data: {
      labels: timeline.map((m) => `${m.year} ${m.period.split(" ")[0]}`),
      datasets: [
        {
          label: "Витрати (₴)",
          data: timeline.map((m) => m.spent),
          borderColor: "#f43f5e",
          backgroundColor: "rgba(244, 63, 94, 0.15)",
          fill: true,
          tension: 0.25,
          pointRadius: 2.5,
        },
        {
          label: "3-міс. середнє",
          data: timeline.map((m) => m.rolling_3m),
          borderColor: "#38bdf8",
          borderWidth: 2.5,
          tension: 0.35,
          pointRadius: 0,
        },
        {
          label: "Бюджет (₴)",
          data: timeline.map((m) => m.budget),
          borderColor: "#10b981",
          borderDash: [4, 4],
          borderWidth: 1.5,
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8", maxRotation: 45, autoSkip: true, maxTicksLimit: 18 }, grid: { color: "rgba(148,163,184,0.08)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
      },
    },
  });

  if (ayYearlyChart) ayYearlyChart.destroy();
  ayYearlyChart = new Chart(el("ayYearlyChart"), {
    type: "bar",
    data: {
      labels: years.map((y) => y.year),
      datasets: [
        {
          label: "Середнє / міс. (₴)",
          data: years.map((y) => y.avg_monthly_spent),
          backgroundColor: ["#6366f1", "#3b82f6", "#f59e0b", "#f43f5e"],
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
      },
    },
  });
}

el("logoutBtn").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  window.location.href = "/login";
});

el("globalSearchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = el("globalSearchInput").value.trim();
  if (q.length < 2) return;
  el("globalSearchMeta").textContent = "Пошук...";
  try {
    const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
    el("globalSearchMeta").innerHTML = `Знайдено: <strong class="text-white">${res.count}</strong> · Разом: <strong class="text-rose-400">${fmtMoney(res.total)}</strong>`;
    const box = el("globalSearchResults");
    box.innerHTML = "";
    if (!res.results.length) {
      box.innerHTML = `<div class="py-4 text-xs text-slate-500 text-center">Нічого не знайдено</div>`;
      return;
    }
    res.results.forEach((r) => {
      const div = document.createElement("div");
      div.className = "py-2 flex items-center justify-between gap-2 text-xs";
      div.innerHTML = `
        <div class="min-w-0">
          <div class="font-medium text-white truncate">${escapeHtml(r.name)}</div>
          <div class="text-slate-400 truncate">${escapeHtml(r.year)} · ${escapeHtml(r.sheet)} · ${escapeHtml(r.date)}</div>
        </div>
        <div class="font-semibold text-rose-300 shrink-0">${fmtMoney(r.amount)}</div>
      `;
      box.appendChild(div);
    });
  } catch (err) {
    el("globalSearchMeta").textContent = err.message;
  }
});

async function loadCategoryTrend(code) {
  if (!code) return;
  const data = await api(`/api/analytics/category-trend?code=${encodeURIComponent(code)}${currentSpreadsheetId ? `&spreadsheet_id=${encodeURIComponent(currentSpreadsheetId)}` : ""}`);
  if (catTrendChart) catTrendChart.destroy();
  catTrendChart = new Chart(el("catTrendChart"), {
    type: "bar",
    data: {
      labels: data.points.map((p) => p.period),
      datasets: [
        { label: "Бюджет", data: data.points.map((p) => p.budget), backgroundColor: "rgba(56, 189, 248, 0.45)", borderRadius: 4 },
        { label: "Витрачено", data: data.points.map((p) => p.spent), backgroundColor: "rgba(244, 63, 94, 0.8)", borderRadius: 4 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
        y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.08)" } },
      },
    },
  });
}

el("catTrendSelect").addEventListener("change", (e) => loadCategoryTrend(e.target.value));

// NBU QR Payment
function setQrAmountMode(isFixed) {
  qrFixedAmount = isFixed;
  el("qrFixedBtn").className = isFixed
    ? "flex-1 sm:flex-initial px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 text-white transition"
    : "flex-1 sm:flex-initial px-3 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-white transition";
  el("qrPayerBtn").className = !isFixed
    ? "flex-1 sm:flex-initial px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 text-white transition"
    : "flex-1 sm:flex-initial px-3 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-white transition";
  el("qrAmountWrap").classList.toggle("hidden", !isFixed);
}

el("qrFixedBtn").addEventListener("click", () => setQrAmountMode(true));
el("qrPayerBtn").addEventListener("click", () => setQrAmountMode(false));

function getQrPayload(save = false) {
  return {
    public_name: el("qrPublicName").value.trim(),
    legal_name: el("qrLegalName").value.trim(),
    tax_id: el("qrTaxId").value.trim(),
    iban: el("qrIban").value.trim(),
    fixed_amount: qrFixedAmount,
    amount: qrFixedAmount ? Number(el("qrAmount").value) || 0 : 0,
    purpose: el("qrPurpose").value.trim(),
    qr_format: "url",
    save,
  };
}

async function generateQr(save = false) {
  try {
    const res = await api(`/api/qr/generate${sidQuery()}`, {
      method: "POST",
      body: JSON.stringify(getQrPayload(save)),
    });
    lastQrSvg = res.svg;
    lastQrUrl = res.url;
    const svgBox = el("qrSvgBox");
    svgBox.innerHTML = res.svg;
    const svgEl = svgBox.querySelector("svg");
    if (svgEl) {
      svgEl.setAttribute("class", "w-full h-full");
    }
    el("qrUrlText").textContent = res.url;
    el("qrOpenLink").href = res.url;
    el("qrActions").classList.remove("hidden");
    if (save) {
      showToast("Реквізити збережено в аркуш «QR Реквізити»");
      await loadQrRecords();
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

el("qrForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await generateQr(false);
});

el("qrSaveBtn").addEventListener("click", async () => {
  if (!el("qrForm").reportValidity()) return;
  await generateQr(true);
});

el("qrCopyBtn").addEventListener("click", async () => {
  if (!lastQrUrl) return;
  await navigator.clipboard.writeText(lastQrUrl);
  showToast("Посилання скопійовано");
});

el("qrDownloadBtn").addEventListener("click", () => {
  if (!lastQrSvg) return;
  const blob = new Blob([lastQrSvg], { type: "image/svg+xml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "nbu-qr.svg";
  a.click();
});

async function loadQrRecords() {
  try {
    const res = await api(`/api/qr${sidQuery()}`);
    const list = el("qrSavedList");
    const records = res.records || [];
    list.innerHTML = "";
    if (!records.length) {
      list.innerHTML = `<div class="p-4 text-xs text-slate-500 text-center">Немає збережених реквізитів</div>`;
      return;
    }
    records.forEach((r, idx) => {
      const div = document.createElement("div");
      div.className = "p-3.5 hover:bg-slate-800/40 flex items-center justify-between gap-3 cursor-pointer transition";
      div.innerHTML = `
        <div class="min-w-0 flex-1">
          <div class="text-sm font-medium text-white truncate">${escapeHtml(r.legal_name)}${r.public_name ? ` (${escapeHtml(r.public_name)})` : ""}</div>
          <div class="text-xs text-slate-400 truncate font-mono">${escapeHtml(r.iban)} · ${escapeHtml(r.tax_id)} · ${r.fixed_amount ? fmtMoney(r.amount) : "Суму вводить платник"}</div>
          <div class="text-[11px] text-slate-500 truncate mt-0.5">${escapeHtml(r.purpose)}</div>
        </div>
        <button class="del-qr text-rose-400 hover:text-rose-300 p-1.5 rounded-lg hover:bg-slate-800 shrink-0" data-row="${r.row}" title="Видалити">${TRASH_ICON}</button>
      `;
      div.addEventListener("click", async (e) => {
        if (e.target.closest(".del-qr")) return;
        el("qrPublicName").value = r.public_name || "";
        el("qrLegalName").value = r.legal_name || "";
        el("qrTaxId").value = r.tax_id || "";
        el("qrIban").value = r.iban || "";
        setQrAmountMode(Boolean(r.fixed_amount));
        el("qrAmount").value = r.amount || 0;
        el("qrPurpose").value = r.purpose || "";
        await generateQr(false);
      });
      div.querySelector(".del-qr").addEventListener("click", async (e) => {
        e.stopPropagation();
        if (!confirm(`Видалити реквізити "${r.legal_name}"?`)) return;
        await api(`/api/qr/${r.row}${sidQuery()}`, { method: "DELETE" });
        showToast("Видалено з «QR Реквізити»");
        await loadQrRecords();
      });
      list.appendChild(div);
      if (idx === 0 && !el("qrLegalName").value) {
        el("qrPublicName").value = r.public_name || "";
        el("qrLegalName").value = r.legal_name || "";
        el("qrTaxId").value = r.tax_id || "";
        el("qrIban").value = r.iban || "";
        setQrAmountMode(Boolean(r.fixed_amount));
        el("qrAmount").value = r.amount || 0;
        el("qrPurpose").value = r.purpose || "";
      }
    });
  } catch (err) {
    showToast(err.message, true);
  }
}

if (window.flatpickr) {
  const fpLocale = { ...(window.flatpickr.l10ns.uk || {}), firstDayOfWeek: 1 };
  datePicker = flatpickr("#txDate", {
    dateFormat: "Y-m-d",
    altInput: true,
    altFormat: "d.m.Y",
    altInputClass: "w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-base sm:text-sm text-white focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer",
    locale: fpLocale,
    disableMobile: true,
  });
  nbuDatePicker = flatpickr("#taxNbuDate", {
    dateFormat: "Y-m-d",
    altInput: true,
    altFormat: "d.m.Y",
    altInputClass: "w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-base sm:text-sm text-white focus:outline-none focus:ring-2 focus:ring-sky-500 cursor-pointer",
    locale: fpLocale,
    disableMobile: true,
  });
}

const hashTab = window.location.hash.startsWith("#tab=") ? window.location.hash.slice(5) : "";
const savedTab = hashTab || localStorage.getItem("pf_active_tab") || "period";

init().then(() => {
  if (savedTab && savedTab !== "period") {
    activateTab(savedTab);
  }
});
