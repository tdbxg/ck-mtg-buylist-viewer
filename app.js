const PAGE_SIZE = 60;
const CART_KEY = "ck-mtg-buylist-cart-v1";
const HISTORY_KEY = "ck-mtg-buylist-history-v1";
const HISTORY_LIMIT = 30;
const DISCLOSURE_KEY = "ck-mtg-disclosure-state-v1";
const LIVE_MOVERS_URL = "https://tdbxg.github.io/mtg-price-radar-live/movers/?v=20260829-72h";
const BUYLIST_WORKFLOW_URL = "https://github.com/tdbxg/ck-mtg-buylist-viewer/actions/workflows/update-buylist.yml";

const state = {
  data: null,
  source: "cards",
  query: "",
  printQuery: "",
  category: "",
  rarity: "",
  edition: "",
  setCode: "",
  recentSet: "",
  minPrice: 0,
  buyingOnly: false,
  foilOnly: false,
  reservedOnly: false,
  withImageOnly: false,
  missingCnOnly: false,
  sort: "creditRatioDesc",
  page: 1,
  results: [],
  hareruya: null,
  hareruyaStatus: "idle",
  fullDataLoaded: false,
  view: "query",
  movers: null,
  moversSource: "ck",
  moversPeriod: "daily",
  moversBasis: "percent",
  moversFormat: "all",
  moversQuery: "",
  cart: new Map(),
  cartQuery: "",
  cartSelected: new Set(),
  history: [],
  ocrIndex: null,
  imageMatches: [],
};

const els = {
  metaLine: document.querySelector("#metaLine"),
  cardCount: document.querySelector("#cardCount"),
  sealedCount: document.querySelector("#sealedCount"),
  rate: document.querySelector("#rate"),
  triggerBuylistUpdateButton: document.querySelector("#triggerBuylistUpdateButton"),
  reloadDataButton: document.querySelector("#reloadDataButton"),
  dataRefreshStatus: document.querySelector("#dataRefreshStatus"),
  queryTab: document.querySelector("#queryTab"),
  moversTab: document.querySelector("#moversTab"),
  queryView: document.querySelector("#queryView"),
  moversView: document.querySelector("#moversView"),
  moversMeta: document.querySelector("#moversMeta"),
  moversCurrent: document.querySelector("#moversCurrent"),
  moversDaily: document.querySelector("#moversDaily"),
  moversWeekly: document.querySelector("#moversWeekly"),
  moversSearch: document.querySelector("#moversSearch"),
  moversWinnersTitle: document.querySelector("#moversWinnersTitle"),
  moversLosersTitle: document.querySelector("#moversLosersTitle"),
  moversWinnersCount: document.querySelector("#moversWinnersCount"),
  moversLosersCount: document.querySelector("#moversLosersCount"),
  moversWinners: document.querySelector("#moversWinners"),
  moversLosers: document.querySelector("#moversLosers"),
  searchInput: document.querySelector("#searchInput"),
  printSearchInput: document.querySelector("#printSearchInput"),
  imageInput: document.querySelector("#imageInput"),
  imageDropZone: document.querySelector("#imageDropZone"),
  imageLayout: document.querySelector("#imageLayout"),
  imageGuessInput: document.querySelector("#imageGuessInput"),
  imageGuessButton: document.querySelector("#imageGuessButton"),
  imageOcrStatus: document.querySelector("#imageOcrStatus"),
  imageBatchResults: document.querySelector("#imageBatchResults"),
  imageBatchTitle: document.querySelector("#imageBatchTitle"),
  imageBatchSummary: document.querySelector("#imageBatchSummary"),
  imageBatchGrid: document.querySelector("#imageBatchGrid"),
  imageExportCodexButton: document.querySelector("#imageExportCodexButton"),
  imageImportCodexButton: document.querySelector("#imageImportCodexButton"),
  imageCodexResultInput: document.querySelector("#imageCodexResultInput"),
  imageAddAllButton: document.querySelector("#imageAddAllButton"),
  typeSelect: document.querySelector("#typeSelect"),
  categoryField: document.querySelector("#categoryField"),
  categorySelect: document.querySelector("#categorySelect"),
  rarityField: document.querySelector("#rarityField"),
  raritySelect: document.querySelector("#raritySelect"),
  editionField: document.querySelector("#editionField"),
  editionSelect: document.querySelector("#editionSelect"),
  editionFinderInput: document.querySelector("#editionFinderInput"),
  editionFinderResults: document.querySelector("#editionFinderResults"),
  setField: document.querySelector("#setField"),
  setSelect: document.querySelector("#setSelect"),
  setFinderInput: document.querySelector("#setFinderInput"),
  setYearSelect: document.querySelector("#setYearSelect"),
  setFinderResults: document.querySelector("#setFinderResults"),
  recentSetsField: document.querySelector("#recentSetsField"),
  recentSets: document.querySelector("#recentSets"),
  minPrice: document.querySelector("#minPrice"),
  buyingOnly: document.querySelector("#buyingOnly"),
  foilOnly: document.querySelector("#foilOnly"),
  reservedOnly: document.querySelector("#reservedOnly"),
  withImageOnly: document.querySelector("#withImageOnly"),
  missingCnOnly: document.querySelector("#missingCnOnly"),
  sortSelect: document.querySelector("#sortSelect"),
  resetButton: document.querySelector("#resetButton"),
  fullDataButton: document.querySelector("#fullDataButton"),
  fastModeNotice: document.querySelector("#fastModeNotice"),
  filterSummary: document.querySelector("#filterSummary"),
  resultCount: document.querySelector("#resultCount"),
  pageLine: document.querySelector("#pageLine"),
  prevButton: document.querySelector("#prevButton"),
  nextButton: document.querySelector("#nextButton"),
  cardsGrid: document.querySelector("#cardsGrid"),
  emptyState: document.querySelector("#emptyState"),
  cartSummary: document.querySelector("#cartSummary"),
  cartRows: document.querySelector("#cartRows"),
  cartEmpty: document.querySelector("#cartEmpty"),
  cartTableWrap: document.querySelector("#cartTableWrap"),
  exportCartButton: document.querySelector("#exportCartButton"),
  clearCartButton: document.querySelector("#clearCartButton"),
  cartSearchInput: document.querySelector("#cartSearchInput"),
  cartSelectVisible: document.querySelector("#cartSelectVisible"),
  removeSelectedCartButton: document.querySelector("#removeSelectedCartButton"),
  cartSelectionSummary: document.querySelector("#cartSelectionSummary"),
  historySummary: document.querySelector("#historySummary"),
  historyRows: document.querySelector("#historyRows"),
  historyEmpty: document.querySelector("#historyEmpty"),
  clearHistoryButton: document.querySelector("#clearHistoryButton"),
  template: document.querySelector("#cardTemplate"),
};

function normalize(text) {
  return String(text || "")
    .trim()
    .toLowerCase()
    .replace(/[^0-9a-z\u4e00-\u9fff]+/g, "");
}

function moneyUsd(value) {
  return `$${Number(value || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function moneyCny(value) {
  return `¥${Number(value || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function moneyEur(value) {
  if (value === null || value === undefined || value === "") return "-";
  return `€${Number(value || 0).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function moneyByCurrency(value, currency = "USD") {
  if (currency === "EUR") return moneyEur(value);
  return moneyUsd(value);
}

function hareruyaView(row) {
  if (state.hareruya && window.CkHareruya) {
    return CkHareruya.quote(state.hareruya, row, {cached:state.hareruyaStatus === "cached"});
  }
  return {priceJpy:null,priceCny:null,spreadCny:null,current:false,url:null,
    status:state.hareruyaStatus === "failed" ? "晴屋加载失败" : "晴屋报价加载中",
    capturedAt:null,finishLabel:"",fxStatus:""};
}

function round2(value) {
  return Math.round(Number(value || 0) * 100) / 100;
}

function pct(value) {
  if (value === null || value === undefined || value === "") return "-";
  return `${(Number(value || 0) * 100).toFixed(1)}%`;
}

function valueRatio(value, base) {
  const numerator = Number(value || 0);
  const denominator = Number(base || 0);
  return denominator ? numerator / denominator : null;
}

function debounce(fn, delay = 140) {
  let timer = 0;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

function buildNameSearch(row) {
  return normalize([
    row.name,
    row.ckName,
    row.flavorName,
    row.cn,
  ].filter(Boolean).join(" "));
}

function buildPrintSearch(row) {
  return normalize([
    row.edition,
    row.variation,
    row.scryfallSetName,
    row.scryfallSet,
    row.collectorNumber,
    row.sku,
  ].filter(Boolean).join(" "));
}

function rowKey(row) {
  return row.sku || `${row.name}|${row.edition}|${row.collectorNumber}|${row.foil ? "foil" : "normal"}`;
}

function classifyRow(row) {
  const text = `${row.edition || ""} ${row.scryfallSetName || ""} ${row.scryfallSet || ""} ${row.variation || ""} ${row.flavorName || ""}`.toLowerCase();
  if (/token|helper|oversized/.test(text)) return "token";
  if (/secret lair|sld/.test(text)) return "secret";
  if (/mystery booster|the list|plist/.test(text)) return "list";
  if (/universes beyond|warhammer|doctor who|fallout|lord of the rings|marvel|spider-man|final fantasy|avatar/.test(text)) return "ub";
  if (/promo|promotional|promo pack|prerelease|media and collaboration|spotlight|wizards play network/.test(text)) return "promo";
  if (/commander|edh/.test(text)) return "commander";
  return "standard";
}

function rarityMatches(row, rarity) {
  if (!rarity) return true;
  const value = String(row.rarity || "").toLowerCase();
  if (rarity === "bulk") return value === "common" || value === "uncommon";
  if (rarity === "mythic") return value === "mythic" || value === "mythic rare";
  return value === rarity;
}

function escapeCsv(value) {
  const text = String(value ?? "");
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function wantsFullData() {
  const params = new URLSearchParams(window.location.search);
  return params.get("full") === "1" || params.get("mode") === "full";
}

function cartSnapshot(row) {
  return {
    key: rowKey(row),
    sku: row.sku || "",
    name: row.name || "",
    cn: row.cn || "",
    edition: row.edition || "",
    scryfallSetName: row.scryfallSetName || "",
    scryfallSet: row.scryfallSet || "",
    collectorNumber: row.collectorNumber || "",
    variation: row.flavorName || row.variation || "",
    foil: !!row.foil,
    cashUsd: Number(row.cashUsd || 0),
    cashCny: Number(row.cashCny || 0),
    creditUsd: Number(row.creditUsd || 0),
    creditCny: Number(row.creditCny || 0),
    retailUsd: Number(row.retailUsd || row.conditions?.nm_price || 0),
    retailCny: Number(row.retailCny || 0),
    qtyBuying: Number(row.qtyBuying || 0),
    releasedAt: row.releasedAt || "",
    rarity: row.rarity || "",
    ckUrl: row.ckUrl || "",
    scryfallUrl: row.scryfallUrl || "",
    qty: 1,
  };
}

function historySnapshot(row) {
  return {
    key: rowKey(row),
    sku: row.sku || "",
    name: row.name || "",
    cn: row.cn || "",
    edition: row.edition || "",
    scryfallSetName: row.scryfallSetName || "",
    scryfallSet: row.scryfallSet || "",
    collectorNumber: row.collectorNumber || "",
    foil: !!row.foil,
    cashUsd: Number(row.cashUsd || 0),
    creditUsd: Number(row.creditUsd || 0),
    retailUsd: Number(row.retailUsd || 0),
    ckUrl: row.ckUrl || "",
    viewedAt: new Date().toISOString(),
  };
}

function withoutHistoryImage(row) {
  const { image: _image, ...historyRow } = row || {};
  return historyRow;
}

function expandPackedData(payload) {
  if (!Array.isArray(payload.fields)) return payload;
  const cardFields = payload.fields;
  const sealedFields = payload.sealedFields || [];
  const expand = (row, fields) => {
    const item = {};
    fields.forEach((field, index) => {
      item[field] = row[index];
    });
    item.cashUsd = Number(item.cashUsd || 0);
    item.cashCny = Number(item.cashCny || 0);
    item.creditUsd = Number(item.creditUsd || 0);
    item.creditCny = Number(item.creditCny || 0);
    item.retailUsd = Number(item.retailUsd || 0);
    item.retailCny = Number(item.retailCny || 0);
    item.qtyBuying = Number(item.qtyBuying || 0);
    item.qtyRetail = Number(item.qtyRetail || 0);
    item.marketUsd = item.marketUsd === null || item.marketUsd === undefined ? null : Number(item.marketUsd || 0);
    item.marketEur = item.marketEur === null || item.marketEur === undefined ? null : Number(item.marketEur || 0);
    item.reserved = Boolean(item.reserved);
    item.conditions = item.conditions || {};
    item.finishes = [];
    item.nameSearch = buildNameSearch(item);
    item.printSearch = buildPrintSearch(item);
    item.search = `${item.nameSearch} ${item.printSearch}`;
    return item;
  };
  return {
    meta: payload.meta || {},
    editions: payload.editions || [],
    sets: payload.sets || [],
    cards: (payload.cards || []).map((row) => expand(row, cardFields)),
    sealed: (payload.sealed || []).map((row) => expand(row, sealedFields)),
  };
}

function restoreSelectValue(select, value, label) {
  if (value && ![...select.options].some(option => option.value === value)) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label || value;
    select.appendChild(option);
  }
  select.value = value;
}

function populateEditions() {
  const current = els.editionSelect.value;
  const currentLabel = els.editionSelect.selectedOptions[0]?.textContent;
  const frag = document.createDocumentFragment();
  const first = document.createElement("option");
  first.value = "";
  first.textContent = "全部CK版本";
  frag.appendChild(first);
  for (const item of state.data.editions) {
    const option = document.createElement("option");
    option.value = item.name;
    const date = item.latestReleasedAt ? ` · ${item.latestReleasedAt}` : "";
    option.textContent = `${item.name} (${item.count})${date}`;
    frag.appendChild(option);
  }
  els.editionSelect.replaceChildren(frag);
  restoreSelectValue(els.editionSelect, current, currentLabel);
  renderEditionFinder();
}

function renderFinderResults(container, items, toButton) {
  const frag = document.createDocumentFragment();
  for (const item of items.slice(0, 16)) frag.appendChild(toButton(item));
  container.replaceChildren(frag);
}

function populateSetYears() {
  const current = els.setYearSelect.value;
  const currentLabel = els.setYearSelect.selectedOptions[0]?.textContent;
  const years = [...new Set(getSets().map((item) => String(item.releasedAt || "").slice(0, 4)).filter(Boolean))].sort((a, b) => b.localeCompare(a));
  const frag = document.createDocumentFragment();
  const first = document.createElement("option");
  first.value = "";
  first.textContent = "全部年份";
  frag.appendChild(first);
  for (const year of years) {
    const option = document.createElement("option");
    option.value = year;
    option.textContent = year;
    frag.appendChild(option);
  }
  els.setYearSelect.replaceChildren(frag);
  restoreSelectValue(els.setYearSelect, current, currentLabel);
}

function renderSetFinder() {
  const query = normalize(els.setFinderInput.value);
  const year = els.setYearSelect.value;
  if (!query && !year) {
    els.setFinderResults.replaceChildren();
    return;
  }
  const matches = getSets().filter((item) => {
    const text = normalize(`${item.code} ${item.name} ${item.releasedAt}`);
    return (!query || text.includes(query)) && (!year || String(item.releasedAt || "").startsWith(year));
  });
  renderFinderResults(els.setFinderResults, matches, (item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "finder-result";
    button.dataset.setFinder = item.code;
    button.innerHTML = `<strong>${String(item.code).toUpperCase()} · ${escapeHtml(item.name)}</strong><small>${item.releasedAt || "未知日期"} · ${item.count} 张</small>`;
    return button;
  });
}

function renderEditionFinder() {
  const query = normalize(els.editionFinderInput.value);
  if (!query) {
    els.editionFinderResults.replaceChildren();
    return;
  }
  const matches = state.data.editions.filter((item) => normalize(`${item.name} ${item.latestReleasedAt}`).includes(query));
  renderFinderResults(els.editionFinderResults, matches, (item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "finder-result";
    button.dataset.editionFinder = item.name;
    button.innerHTML = `<strong>${escapeHtml(item.name)}</strong><small>${item.latestReleasedAt || "未知日期"} · ${item.count} 张</small>`;
    return button;
  });
}

function getSets() {
  if (Array.isArray(state.data.sets) && state.data.sets.length) {
    return [...state.data.sets].sort((a, b) => {
      const byDate = String(b.releasedAt || "").localeCompare(String(a.releasedAt || ""));
      if (byDate) return byDate;
      return Number(b.maxCashUsd || 0) - Number(a.maxCashUsd || 0);
    });
  }
  const bySet = new Map();
  for (const row of state.data.cards) {
    const code = row.scryfallSet || "";
    const name = row.scryfallSetName || "";
    if (!code || !name) continue;
    const current = bySet.get(code) || {
      code,
      name,
      releasedAt: row.releasedAt || "",
      count: 0,
      maxCash: 0,
    };
    current.count += 1;
    current.maxCash = Math.max(current.maxCash, row.cashUsd || 0);
    if ((row.releasedAt || "") > current.releasedAt) current.releasedAt = row.releasedAt || "";
    bySet.set(code, current);
  }
  return [...bySet.values()].sort((a, b) => {
    const byDate = b.releasedAt.localeCompare(a.releasedAt);
    if (byDate) return byDate;
    return b.maxCash - a.maxCash;
  });
}

function populateSets() {
  const current = els.setSelect.value;
  const currentLabel = els.setSelect.selectedOptions[0]?.textContent;
  const frag = document.createDocumentFragment();
  const first = document.createElement("option");
  first.value = "";
  first.textContent = "全部系列";
  frag.appendChild(first);
  for (const item of getSets()) {
    const option = document.createElement("option");
    option.value = item.code;
    option.textContent = `${String(item.code).toUpperCase()} · ${item.name} (${item.count})${item.releasedAt ? ` · ${item.releasedAt}` : ""}`;
    frag.appendChild(option);
  }
  els.setSelect.replaceChildren(frag);
  restoreSelectValue(els.setSelect, current, currentLabel);
  populateSetYears();
  renderSetFinder();
}

function getRecentSets(limit = 18) {
  return getSets()
    .filter((item) => item.count >= 5)
    .sort((a, b) => {
      const byDate = String(b.releasedAt || "").localeCompare(String(a.releasedAt || ""));
      if (byDate) return byDate;
      return Number(b.count || 0) - Number(a.count || 0);
    })
    .slice(0, limit);
}

function populateRecentSets() {
  const frag = document.createDocumentFragment();
  const clear = document.createElement("button");
  clear.type = "button";
  clear.className = "set-chip active";
  clear.dataset.set = "";
  clear.innerHTML = "<span>全部近期/旧系列</span><small>清除</small>";
  frag.appendChild(clear);

  for (const item of getRecentSets()) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "set-chip";
    button.dataset.set = item.code;
    button.innerHTML = `<span>${String(item.code).toUpperCase()} · ${item.name}</span><small>${item.releasedAt || "-"} · ${item.count}</small>`;
    frag.appendChild(button);
  }
  els.recentSets.replaceChildren(frag);
}

function updateRecentSetButtons() {
  for (const button of els.recentSets.querySelectorAll(".set-chip")) {
    button.classList.toggle("active", button.dataset.set === state.recentSet);
  }
}

function applySort(rows) {
  const creditRetailRatio = (row) => valueRatio(row.creditUsd, row.retailUsd || row.conditions?.nm_price) ?? -1;
  const references = new Map();
  const reference = row => {
    if (!references.has(row)) references.set(row, hareruyaView(row));
    return references.get(row);
  };
  const referenceSort = (a, b, field) => {
    const av = reference(a)[field], bv = reference(b)[field];
    if (av === null) return bv === null ? 0 : 1;
    if (bv === null) return -1;
    return bv - av;
  };
  const sorters = {
    creditRatioDesc: (a, b) => creditRetailRatio(b) - creditRetailRatio(a),
    creditDesc: (a, b) => b.creditUsd - a.creditUsd,
    cashDesc: (a, b) => b.cashUsd - a.cashUsd,
    cashAsc: (a, b) => a.cashUsd - b.cashUsd,
    qtyDesc: (a, b) => b.qtyBuying - a.qtyBuying,
    hareruyaDesc: (a, b) => referenceSort(a, b, "priceJpy"),
    hareruyaSpreadDesc: (a, b) => referenceSort(a, b, "spreadCny"),
    nameAsc: (a, b) => a.name.localeCompare(b.name),
    editionAsc: (a, b) => (a.edition || "").localeCompare(b.edition || ""),
  };
  return rows.sort(sorters[state.sort] || sorters.creditRatioDesc);
}

function filterRows() {
  const rows = state.source === "cards" ? state.data.cards : state.data.sealed;
  const query = normalize(state.query);
  const printQuery = normalize(state.printQuery);
  const minPrice = Number(state.minPrice || 0);
  let next = rows.filter((row) => {
    const nameSearch = row.nameSearch || buildNameSearch(row) || row.search || "";
    const versionSearch = row.printSearch || buildPrintSearch(row) || row.search || "";
    if (query && !nameSearch.includes(query)) return false;
    if (printQuery && !versionSearch.includes(printQuery)) return false;
    if (state.source === "cards" && state.category && classifyRow(row) !== state.category) return false;
    if (state.source === "cards" && !rarityMatches(row, state.rarity)) return false;
    if (state.source === "cards" && state.recentSet && row.scryfallSet !== state.recentSet) return false;
    if (state.source === "cards" && state.setCode && row.scryfallSet !== state.setCode) return false;
    if (state.edition && row.edition !== state.edition) return false;
    if (row.cashUsd < minPrice) return false;
    if (state.source === "cards" && state.buyingOnly && !row.activeBuying) return false;
    if (state.source === "cards" && state.foilOnly && !row.foil) return false;
    if (state.source === "cards" && state.reservedOnly && !row.reserved) return false;
    if (state.withImageOnly && !row.image) return false;
    if (state.source === "cards" && state.missingCnOnly && row.cn) return false;
    return true;
  });
  state.results = applySort(next);
  state.page = Math.min(state.page, Math.max(1, Math.ceil(state.results.length / PAGE_SIZE)));
}

function renderCard(row) {
  const node = els.template.content.firstElementChild.cloneNode(true);
  const imgBox = node.querySelector(".thumb");
  const img = node.querySelector("img");
  const h2 = node.querySelector("h2");
  const badge = node.querySelector(".badge");
  const cn = node.querySelector(".cn");
  const details = node.querySelector(".details");
  const prices = node.querySelector(".prices");
  const links = node.querySelector(".links");
  node.dataset.key = rowKey(row);
  const hareruya = state.source === "cards" ? hareruyaView(row) : null;
  const ckRetailUsd = Number(row.retailUsd || row.conditions?.nm_price || 0);
  const ckRetailCny = Number(row.retailCny || 0);
  const cashRetailRatio = valueRatio(row.cashUsd, ckRetailUsd);
  const creditRetailRatio = valueRatio(row.creditUsd, ckRetailUsd);
  const spreadCny = hareruya?.spreadCny ?? null;
  const spreadClass = spreadCny === null || !hareruya.current ? "" : spreadCny >= 0 ? "good" : "bad";
  const spreadText = spreadCny === null ? "-" : `${spreadCny >= 0 ? "+" : "-"}${moneyCny(Math.abs(spreadCny))}`;
  const hareruyaPrice = hareruya?.priceJpy === null || !hareruya ? "-"
    : `JP¥${hareruya.priceJpy.toLocaleString("zh-CN", {maximumFractionDigits:2})}`;
  const hareruyaTime = hareruya?.capturedAt && window.CkHareruya ? CkHareruya.date(hareruya.capturedAt) : "未注明";
  const hareruyaRetry = ["failed","cached"].includes(state.hareruyaStatus)
    ? '<button type="button" class="hareruya-retry" data-hareruya-retry title="重新读取晴屋报价" aria-label="重新读取晴屋报价">↻</button>' : "";

  h2.textContent = row.name;
  if (row.image) {
    img.alt = row.cn ? `${row.cn} / ${row.name}` : row.name;
    if (window.CardImages) CardImages.attach(img, row.image);
    else img.src = row.image;
  } else {
    img.remove();
    imgBox.classList.add("empty");
  }

  if (state.source === "cards") {
    badge.textContent = row.foil ? "Foil" : "Normal";
    badge.classList.toggle("foil", row.foil);
    if (row.activeBuying === false) {
      badge.textContent = "暂不收购";
      badge.classList.add("inactive");
    }
    cn.textContent = row.cn || "未匹配中文名";
    if (!row.cn) cn.style.color = "var(--danger)";
    const skinName = row.flavorName || row.variation || "";
    const hasRealSkinName = Boolean(row.flavorName);
    const skinCnLine = hasRealSkinName && row.flavorCn ? `<div>皮肤中文：<strong>${row.flavorCn}</strong></div>` : "";
    const ckNameLine = row.ckName && row.ckName !== row.name ? `<div>CK名称：${row.ckName}</div>` : "";
    const cnSource = row.cnSource || row.match || "";
    const cnSourceLine = cnSource === "placeholder"
      ? `<div>中文来源：<strong>暂缺官方中文</strong></div>`
      : cnSource.startsWith("generated_")
        ? `<div>中文来源：<strong>补充翻译</strong></div>`
        : "";
    const imageSourceLine = row.imageSource === "name_fallback" ? `<div>图片：同名参考图</div>` : "";
    const conditionRows = [["NM", "nm", "NM"], ["EX", "ex", "约 LP"], ["VG", "vg", "约 SP/MP"], ["G", "g", "约 HP"]]
      .map(([label, key, reference]) => {
        const price = Number(row.conditions?.[`${key}_price`] || 0);
        const quantity = row.conditions?.[`${key}_qty`];
        const cny = price * Number(state.data?.meta?.usdCny || 0);
        const priceText = price ? `${moneyUsd(price)} / ${moneyCny(cny)}` : "-";
        const qtyText = quantity === undefined || quantity === null ? "-" : `${Number(quantity).toLocaleString("zh-CN")} 张`;
        return `<tr><th>${label}<small>${reference}</small></th><td>${priceText}</td><td>${qtyText}</td></tr>`;
      }).join("");
    const hareruyaLink = hareruya.url
      ? `<a href="${CkHareruya.escape(hareruya.url)}" target="_blank" rel="noreferrer">晴屋回收原页</a>`
      : "";
    details.innerHTML = `
      <div>CK版本：<strong>${row.edition || "-"}</strong></div>
      <div>Scryfall版本：<strong>${row.scryfallSet ? String(row.scryfallSet).toUpperCase() : "-"}</strong>${row.collectorNumber ? ` #${row.collectorNumber}` : ""}${row.scryfallSetName ? ` · ${row.scryfallSetName}` : ""}</div>
      ${skinName ? `<div>变体/皮肤：<strong>${skinName}</strong></div>` : ""}
      ${skinCnLine}
      ${ckNameLine}
      ${cnSourceLine}
      ${imageSourceLine}
      <div>SKU：${row.sku || "-"}</div>
      <div>稀有度：${row.rarity || "-"} ｜ 发售：${row.releasedAt || "-"} ｜ 工艺：${Array.isArray(row.finishes) && row.finishes.length ? row.finishes.join(", ") : "-"}</div>
      <div>状态：${row.activeBuying === false ? "暂不收购" : "当前收购"} ｜ 收购数量：${row.qtyBuying.toLocaleString("zh-CN")} ｜ 零售库存：${row.qtyRetail.toLocaleString("zh-CN")}</div>
      ${row.reserved ? `<div>保留牌表：<strong class="reserved-mark">RL</strong> ｜ 品相以 CK 实物判定为准</div>` : ""}
      <div class="condition-block"><strong>CK 品相零售价 / 库存</strong><table class="condition-table"><tbody>${conditionRows}</tbody></table><div class="condition-help">仅作国内常用分级参考：CK 的 EX/VG/G 以实际磨损判定；Damage 通常属于 BG（Below Good），没有独立报价。<a href="https://www.cardkingdom.com/purchasing/how_to_sell" target="_blank" rel="noreferrer">CK 官方品相示例图</a></div></div>
      <div>CK正常售价：<strong>${ckRetailUsd ? moneyUsd(ckRetailUsd) : "-"}</strong>${ckRetailCny ? ` / ${moneyCny(ckRetailCny)}` : ""}</div>
      <div>现金/售价：<strong>${pct(cashRetailRatio)}</strong> ｜ 积分/售价：<strong>${pct(creditRetailRatio)}</strong></div>
      ${hareruya.capturedAt ? `<div>晴屋核价（北京时间）：${hareruyaTime} · EN / NM · ${CkHareruya.escape(hareruya.finishLabel)}</div>` : ""}
    `;
    links.innerHTML = `
      <a href="${row.ckUrl}" target="_blank" rel="noreferrer">Card Kingdom</a>
      ${row.scryfallUrl ? `<a href="${row.scryfallUrl}" target="_blank" rel="noreferrer">Scryfall精确版本</a>` : ""}
      ${hareruyaLink}
    `;
    const controls = document.createElement("div");
    controls.className = "cart-controls";
    const cartItem = state.cart.get(rowKey(row));
    controls.innerHTML = `
      <button class="add-cart ${cartItem ? "in-cart" : ""}" type="button" data-key="${rowKey(row)}">${cartItem ? `已加入 ×${cartItem.qty}` : "加入回收车"}</button>
    `;
    links.after(controls);
  } else {
    badge.textContent = row.shipsInternationally ? "Intl" : "US";
    cn.textContent = "密封产品";
    details.innerHTML = `
      <div>版本：<strong>${row.edition || "-"}</strong></div>
      <div>收购数量：${row.qtyBuying.toLocaleString("zh-CN")} ｜ 零售库存：${row.qtyRetail.toLocaleString("zh-CN")}</div>
      <div>可国际运输：${row.shipsInternationally ? "是" : "否"}</div>
    `;
    links.innerHTML = `<a href="${row.ckUrl}" target="_blank" rel="noreferrer">Card Kingdom</a>`;
  }

  prices.innerHTML = `
    <div class="price"><span>现金回收</span><strong>${moneyUsd(row.cashUsd)}</strong><span>${moneyCny(row.cashCny)}</span></div>
    <div class="price"><span>店铺积分估算</span><strong>${moneyUsd(row.creditUsd)}</strong><span>${moneyCny(row.creditCny)}</span></div>
    <div class="price retail"><span>CK正常售价</span><strong>${ckRetailUsd ? moneyUsd(ckRetailUsd) : "-"}</strong><span>${ckRetailCny ? moneyCny(ckRetailCny) : "见CK链接"}</span></div>
    <div class="price ratio"><span>回收/售价</span><strong>现金 ${pct(cashRetailRatio)}</strong><span>积分 ${pct(creditRetailRatio)}</span></div>
    ${hareruya ? `<div class="price market hareruya"><span>晴屋回收</span><strong>${hareruyaPrice}</strong><span>${hareruya.priceCny === null ? "-" : `CNY ${moneyCny(hareruya.priceCny)}`}</span><small>${hareruya.status}${hareruyaRetry}</small>${hareruya.finishLabel ? `<small>EN / NM · ${CkHareruya.escape(hareruya.finishLabel)}</small>` : ""}</div>
    <div class="price market hareruya-spread"><span>晴屋−CK售价</span><strong class="${spreadClass}">${spreadText}</strong><small>${hareruya.fxStatus || (spreadCny === null ? "暂无可比报价" : hareruya.current ? "毛价差 · 未计费用" : "历史毛价差 · 未计费用")}</small></div>` : ""}
  `;
  return node;
}

function render() {
  filterRows();
  const total = state.results.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const start = (state.page - 1) * PAGE_SIZE;
  const rows = state.results.slice(start, start + PAGE_SIZE);

  els.resultCount.textContent = total.toLocaleString("zh-CN");
  els.pageLine.textContent = `${state.page} / ${pages}`;
  els.prevButton.disabled = state.page <= 1;
  els.nextButton.disabled = state.page >= pages;
  els.emptyState.hidden = total !== 0;
  els.cardsGrid.hidden = total === 0;

  const frag = document.createDocumentFragment();
  for (const row of rows) frag.appendChild(renderCard(row));
  els.cardsGrid.replaceChildren(frag);
  updateRecentSetButtons();
}

function moversPct(value) {
  if (value === null || value === undefined || value === "") return "-";
  const number = Number(value || 0);
  return `${number > 0 ? "+" : ""}${number.toFixed(1)}%`;
}

const MOVER_FORMAT_LABELS = {
  all: "全部",
  standard: "标准",
  pioneer: "先驱",
  modern: "摩登",
  legacy: "薪传",
  special: "特选",
};

const MOVER_SOURCE_LABELS = {
  ck: "CK回收价",
  ckretail: "CK正常售价",
  tcgplayer: "TCGplayer参考价",
};

function moversRows() {
  if (!state.movers) return { winners: [], losers: [] };
  const marketSource = state.moversSource === "ck" ? null : state.movers.marketSources?.[state.moversSource];
  const periodData = marketSource
    ? (marketSource[state.moversPeriod] || {})
    : (state.movers[state.moversPeriod] || {});
  const unavailable = state.moversSource !== "ck" && !marketSource;
  const scopedData = state.moversFormat === "all"
    ? periodData
    : (periodData.formats?.[state.moversFormat] || periodData);
  const source = state.moversBasis === "dollar"
    ? { winners: scopedData.dollarsUp || [], losers: scopedData.dollarsDown || [] }
    : { winners: scopedData.winners || [], losers: scopedData.losers || [] };
  const query = normalize(state.moversQuery);
  const matches = (row) => !query || normalize([
    row.name,
    row.cn,
    row.edition,
    row.setName,
    row.setCode,
    row.collectorNumber,
    row.sku,
  ].join(" ")).includes(query);
  const usesServerFormat = state.moversFormat === "all" || !!periodData.formats?.[state.moversFormat];
  const inFormat = (row) => usesServerFormat || row.formatBucket === state.moversFormat;
  return {
    winners: source.winners.filter((row) => matches(row) && inFormat(row)).slice(0, 50),
    losers: source.losers.filter((row) => matches(row) && inFormat(row)).slice(0, 50),
    unavailable,
    sourceMeta: marketSource || null,
  };
}

function renderMoverRow(row, index) {
  const previous = row.previousPrice ?? row.previousCashUsd;
  const current = row.currentPrice ?? row.cashUsd;
  const change = row.changePrice ?? row.changeUsd;
  const up = Number(change || 0) > 0;
  const setText = [row.setCode, row.collectorNumber ? `#${row.collectorNumber}` : ""].filter(Boolean).join(" ");
  const image = row.image || "";
  const imageHtml = image ? `<img src="${image}" alt="">` : `<div class="mover-img-empty"></div>`;
  return `
    <tr>
      <td class="mover-rank">${index + 1}</td>
      <td class="mover-card-cell">
        ${imageHtml}
        <div>
          <strong>${row.name || "-"}</strong>
          <span>${row.cn ? `中文参考：${row.cn}` : "中文暂缺，以英文名为准"}</span>
        </div>
      </td>
      <td>
        <strong>${setText || "-"}</strong>
        <span>${row.setName || row.edition || "-"}</span>
      </td>
      <td class="mover-num">${moneyByCurrency(previous, row.currency)}</td>
      <td class="mover-num">${moneyByCurrency(current, row.currency)}</td>
      <td class="mover-num mover-change ${up ? "up" : "down"}">
        <span>${up ? "↑" : "↓"}${moneyByCurrency(Math.abs(Number(change || 0)), row.currency)}</span>
        <small>${moversPct(row.changePct)}</small>
      </td>
    </tr>
  `;
}

function renderMovers() {
  if (!state.movers) return;
  const rows = moversRows();
  const basisText = state.moversBasis === "percent" ? "%" : "$";
  const formatText = MOVER_FORMAT_LABELS[state.moversFormat] || "全部";
  const sourceText = MOVER_SOURCE_LABELS[state.moversSource] || "价格";
  els.moversWinnersTitle.textContent = `${sourceText} · ${formatText}上涨榜 by ${basisText}`;
  els.moversLosersTitle.textContent = `${sourceText} · ${formatText}下跌榜 by ${basisText}`;
  els.moversWinnersCount.textContent = `${rows.winners.length} cards`;
  els.moversLosersCount.textContent = `${rows.losers.length} cards`;
  if (rows.unavailable) {
    const sourceName = MOVER_SOURCE_LABELS[state.moversSource] || "该价格源";
    const message = `${sourceName}变动榜需要连续保存历史市场价。当前版本会用 Scryfall 公开价格字段建立快照，下一次半天更新后开始出现涨跌。`;
    const empty = `<tr><td class="movers-empty-row" colspan="6">${message}</td></tr>`;
    els.moversWinners.innerHTML = empty;
    els.moversLosers.innerHTML = empty;
    els.moversWinnersCount.textContent = "待接入";
    els.moversLosersCount.textContent = "待接入";
    return;
  }
  els.moversWinners.innerHTML = rows.winners.length
    ? rows.winners.map(renderMoverRow).join("")
    : `<tr><td class="movers-empty-row" colspan="6">${sourceText}暂无符合条件的上涨记录；如果刚接入参考价，请等下一次半天自动更新形成对比。</td></tr>`;
  els.moversLosers.innerHTML = rows.losers.length
    ? rows.losers.map(renderMoverRow).join("")
    : `<tr><td class="movers-empty-row" colspan="6">${sourceText}暂无符合条件的下跌记录；如果刚接入参考价，请等下一次半天自动更新形成对比。</td></tr>`;
}

function wantsMoversView() {
  const params = new URLSearchParams(window.location.search);
  return window.location.hash === "#movers" || params.get("view") === "movers";
}

async function loadMovers() {
  if (state.movers) {
    renderMovers();
    return;
  }
  els.moversMeta.textContent = "正在载入价格变动数据...";
  const response = await fetch(`./movers.json?v=${Date.now()}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`movers fetch failed: ${response.status}`);
  state.movers = await response.json();
  const meta = state.movers.meta || {};
  els.moversCurrent.textContent = meta.currentDataAt || "-";
  els.moversDaily.textContent = Number(state.movers.daily?.changedRows || 0).toLocaleString("zh-CN");
  els.moversWeekly.textContent = Number(state.movers.weekly?.changedRows || 0).toLocaleString("zh-CN");
  els.moversMeta.textContent = `当前：${meta.currentDataAt || "-"} ｜ Daily 对比：${meta.dailyPreviousDataAt || "-"} ｜ Weekly 对比：${meta.weeklyPreviousDataAt || "-"} ｜ 中文名仅供参考，以英文名/系列编号为准`;
  renderMovers();
}

function switchView(view, updateHash = true) {
  state.view = view === "movers" ? "movers" : "query";
  const movers = state.view === "movers";
  els.queryView.hidden = movers;
  els.moversView.hidden = !movers;
  document.body.classList.toggle("movers-mode", movers);
  els.queryTab.classList.toggle("active", !movers);
  els.moversTab.classList.toggle("active", movers);
  if (updateHash) history.replaceState(null, "", movers ? "#movers" : "#query");
  if (movers) {
    loadMovers().catch((error) => {
      console.error(error);
      els.moversMeta.textContent = "价格变动数据加载失败，请稍后刷新。";
    });
  }
}

function readControls() {
  state.source = els.typeSelect.value;
  state.query = els.searchInput.value;
  state.printQuery = els.printSearchInput.value;
  state.category = state.source === "cards" ? els.categorySelect.value : "";
  state.rarity = state.source === "cards" ? els.raritySelect.value : "";
  if (state.source !== "cards") state.recentSet = "";
  const selectedSet = state.source === "cards" ? els.setSelect.value : "";
  if (selectedSet !== state.recentSet) state.recentSet = "";
  state.setCode = selectedSet;
  state.edition = state.source === "cards" ? els.editionSelect.value : "";
  state.minPrice = Number(els.minPrice.value || 0);
  state.buyingOnly = state.source === "cards" && els.buyingOnly.checked;
  state.foilOnly = els.foilOnly.checked;
  state.reservedOnly = els.reservedOnly.checked;
  state.withImageOnly = els.withImageOnly.checked;
  state.missingCnOnly = els.missingCnOnly.checked;
  state.sort = els.sortSelect.value;
  els.recentSetsField.style.display = state.source === "cards" ? "" : "none";
  els.categoryField.style.display = state.source === "cards" ? "" : "none";
  els.rarityField.style.display = state.source === "cards" ? "" : "none";
  els.setField.style.display = state.source === "cards" ? "" : "none";
  els.editionField.style.display = state.source === "cards" ? "" : "none";
  els.buyingOnly.closest("label").style.display = state.source === "cards" ? "" : "none";
  els.foilOnly.closest("label").style.display = state.source === "cards" ? "" : "none";
  els.reservedOnly.closest("label").style.display = state.source === "cards" ? "" : "none";
  els.missingCnOnly.closest("label").style.display = state.source === "cards" ? "" : "none";
  updateFilterSummary();
}

function updateFilterSummary() {
  if (!els.filterSummary) return;
  const active = [
    state.category,
    state.rarity,
    state.setCode,
    state.edition,
    state.minPrice > 0 ? String(state.minPrice) : "",
    state.buyingOnly ? "buying" : "",
    state.foilOnly ? "foil" : "",
    state.reservedOnly ? "reserved" : "",
    state.withImageOnly ? "image" : "",
    state.missingCnOnly ? "cn" : "",
  ].filter(Boolean).length;
  els.filterSummary.textContent = active ? `${active} 项已筛选` : "默认筛选";
}

function disclosureState() {
  try {
    return JSON.parse(localStorage.getItem(DISCLOSURE_KEY) || "{}");
  } catch (error) {
    return {};
  }
}

function restoreDisclosureState() {
  const saved = disclosureState();
  document.querySelectorAll("details[data-disclosure]").forEach((item) => {
    const key = item.dataset.disclosure;
    if (Object.prototype.hasOwnProperty.call(saved, key)) item.open = Boolean(saved[key]);
  });
}

function bindDisclosureState() {
  document.querySelectorAll("details[data-disclosure]").forEach((item) => {
    item.addEventListener("toggle", () => {
      const saved = disclosureState();
      saved[item.dataset.disclosure] = item.open;
      localStorage.setItem(DISCLOSURE_KEY, JSON.stringify(saved));
    });
  });
}

function openDisclosure(key) {
  const item = document.querySelector(`details[data-disclosure="${key}"]`);
  if (item && !item.open) item.open = true;
}

function bindEvents() {
  const rerender = debounce(() => {
    state.page = 1;
    readControls();
    render();
    ensureCompleteSearch();
  });
  els.triggerBuylistUpdateButton.addEventListener("click", () => {
    window.open(BUYLIST_WORKFLOW_URL, "_blank", "noopener,noreferrer");
    els.dataRefreshStatus.textContent = "已打开更新页；新数据发布后会自动更新";
  });
  els.reloadDataButton.addEventListener("click", () => {
    els.reloadDataButton.disabled = true;
    els.dataRefreshStatus.textContent = "正在重新读取最新回收数据...";
    window.location.reload();
  });
  els.queryTab.addEventListener("click", () => switchView("query"));
  els.moversTab.addEventListener("click", (event) => {
    event.preventDefault();
    window.location.href = LIVE_MOVERS_URL;
  });
  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const typing = target instanceof HTMLInputElement || target instanceof HTMLSelectElement || target instanceof HTMLTextAreaElement;
    if (event.key === "/" && !typing) {
      event.preventDefault();
      switchView("query");
      els.searchInput.focus();
    }
  });
  els.moversSearch.addEventListener("input", debounce(() => {
    state.moversQuery = els.moversSearch.value;
    renderMovers();
  }));
  document.querySelectorAll("[data-movers-source]").forEach((button) => {
    button.addEventListener("click", () => {
      state.moversSource = button.dataset.moversSource;
      document.querySelectorAll("[data-movers-source]").forEach((item) => item.classList.toggle("active", item === button));
      renderMovers();
    });
  });
  document.querySelectorAll("[data-movers-period]").forEach((button) => {
    button.addEventListener("click", () => {
      state.moversPeriod = button.dataset.moversPeriod;
      document.querySelectorAll("[data-movers-period]").forEach((item) => item.classList.toggle("active", item === button));
      renderMovers();
    });
  });
  document.querySelectorAll("[data-movers-basis]").forEach((button) => {
    button.addEventListener("click", () => {
      state.moversBasis = button.dataset.moversBasis;
      document.querySelectorAll("[data-movers-basis]").forEach((item) => item.classList.toggle("active", item === button));
      renderMovers();
    });
  });
  document.querySelectorAll("[data-movers-format]").forEach((button) => {
    button.addEventListener("click", () => {
      state.moversFormat = button.dataset.moversFormat;
      document.querySelectorAll("[data-movers-format]").forEach((item) => item.classList.toggle("active", item === button));
      renderMovers();
    });
  });
  for (const el of [els.searchInput, els.printSearchInput, els.typeSelect, els.categorySelect, els.raritySelect, els.setSelect, els.editionSelect, els.minPrice, els.buyingOnly, els.foilOnly, els.reservedOnly, els.withImageOnly, els.missingCnOnly, els.sortSelect]) {
    el.addEventListener("input", rerender);
    el.addEventListener("change", rerender);
  }
  els.setFinderInput.addEventListener("input", renderSetFinder);
  els.setYearSelect.addEventListener("change", renderSetFinder);
  els.setFinderResults.addEventListener("click", (event) => {
    const button = event.target.closest("[data-set-finder]");
    if (!button) return;
    els.typeSelect.value = "cards";
    els.setSelect.value = button.dataset.setFinder;
    els.editionSelect.value = "";
    els.setFinderInput.value = button.textContent.trim();
    state.page = 1;
    readControls();
    render();
    ensureCompleteSearch();
  });
  els.editionFinderInput.addEventListener("input", renderEditionFinder);
  els.editionFinderResults.addEventListener("click", (event) => {
    const button = event.target.closest("[data-edition-finder]");
    if (!button) return;
    els.typeSelect.value = "cards";
    els.editionSelect.value = button.dataset.editionFinder;
    state.page = 1;
    readControls();
    render();
    ensureCompleteSearch();
  });
  els.cardsGrid.addEventListener("click", event => {
    if (event.target.closest("[data-hareruya-retry]")) loadHareruyaData();
  });
  els.fullDataButton.addEventListener("click", () => loadFullData().catch(showFullDataError));
  els.recentSets.addEventListener("click", (event) => {
    const button = event.target.closest(".set-chip");
    if (!button) return;
    els.typeSelect.value = "cards";
    els.setSelect.value = button.dataset.set || "";
    els.editionSelect.value = "";
    state.source = "cards";
    state.edition = "";
    state.setCode = button.dataset.set || "";
    state.recentSet = button.dataset.set || "";
    state.page = 1;
    readControls();
    render();
    ensureCompleteSearch();
  });
  els.prevButton.addEventListener("click", () => {
    state.page = Math.max(1, state.page - 1);
    render();
  });
  els.nextButton.addEventListener("click", () => {
    state.page += 1;
    render();
  });
  els.cardsGrid.addEventListener("click", (event) => {
    const button = event.target.closest(".add-cart");
    if (!button) return;
    const row = state.results.find((item) => rowKey(item) === button.dataset.key);
    if (!row) return;
    addToCart(row);
  });
  els.cardsGrid.addEventListener("click", (event) => {
    const card = event.target.closest(".card");
    if (!card) return;
    const row = state.results.find((item) => rowKey(item) === card.dataset.key);
    if (!row) return;
    addHistory(row);
  });
  els.cartRows.addEventListener("input", (event) => {
    const input = event.target.closest(".cart-qty");
    if (!input) return;
    updateCartQty(input.dataset.key, Number(input.value || 0));
  });
  els.cartRows.addEventListener("click", (event) => {
    const button = event.target.closest(".remove-cart");
    if (!button) return;
    removeFromCart(button.dataset.key);
  });
  els.cartRows.addEventListener("change", (event) => {
    const checkbox = event.target.closest(".cart-select");
    if (!checkbox) return;
    if (checkbox.checked) state.cartSelected.add(checkbox.dataset.key);
    else state.cartSelected.delete(checkbox.dataset.key);
    renderCart();
  });
  els.cartSearchInput.addEventListener("input", () => {
    state.cartQuery = els.cartSearchInput.value;
    renderCart();
  });
  els.cartSelectVisible.addEventListener("change", () => {
    const visible = cartVisibleRows();
    for (const row of visible) {
      if (els.cartSelectVisible.checked) state.cartSelected.add(row.key);
      else state.cartSelected.delete(row.key);
    }
    renderCart();
  });
  els.removeSelectedCartButton.addEventListener("click", removeSelectedCart);
  els.exportCartButton.addEventListener("click", exportCartCsv);
  els.clearCartButton.addEventListener("click", clearCart);
  els.clearHistoryButton.addEventListener("click", clearHistory);
  els.historyRows.addEventListener("click", (event) => {
    const button = event.target.closest("[data-history-key]");
    if (!button) return;
    const row = state.history.find((item) => item.key === button.dataset.historyKey);
    if (!row) return;
    els.typeSelect.value = "cards";
    els.searchInput.value = row.name;
    state.page = 1;
    readControls();
    render();
  });
  els.resetButton.addEventListener("click", () => {
    els.searchInput.value = "";
    els.printSearchInput.value = "";
    els.typeSelect.value = "cards";
    els.categorySelect.value = "";
    els.raritySelect.value = "";
    els.setSelect.value = "";
    els.editionSelect.value = "";
    state.setCode = "";
    state.recentSet = "";
    els.minPrice.value = "0";
    els.buyingOnly.checked = false;
    els.foilOnly.checked = false;
    els.reservedOnly.checked = false;
    els.withImageOnly.checked = false;
    els.missingCnOnly.checked = false;
    els.sortSelect.value = "creditRatioDesc";
    state.page = 1;
    readControls();
    render();
  });
  els.imageInput.addEventListener("change", () => handleImageFile(els.imageInput.files && els.imageInput.files[0]));
  els.imageGuessButton.addEventListener("click", () => applyImageGuess(els.imageGuessInput.value));
  els.imageGuessInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") applyImageGuess(els.imageGuessInput.value);
  });
  for (const eventName of ["dragenter", "dragover"]) {
    els.imageDropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      els.imageDropZone.classList.add("dragover");
    });
    document.addEventListener(eventName, (event) => {
      event.preventDefault();
      els.imageDropZone.classList.add("dragover");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    els.imageDropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      els.imageDropZone.classList.remove("dragover");
    });
    document.addEventListener(eventName, (event) => {
      event.preventDefault();
      if (eventName === "drop") return;
      els.imageDropZone.classList.remove("dragover");
    });
  }
  els.imageDropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    handleImageFile(file);
  });
  document.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) handleImageFile(file);
  });
  els.imageBatchGrid.addEventListener("change", (event) => {
    const select = event.target.closest("[data-image-match]");
    if (!select) return;
    const match = state.imageMatches[Number(select.dataset.imageMatch)];
    if (!match) return;
    match.selected = select.value === "" ? -1 : Number(select.value);
    renderImageMatches();
  });
  els.imageBatchGrid.addEventListener("click", (event) => {
    const add = event.target.closest("[data-image-add]");
    if (add) {
      addImageMatchToCart(Number(add.dataset.imageAdd));
      return;
    }
    const search = event.target.closest("[data-image-search]");
    if (search) {
      const match = state.imageMatches[Number(search.dataset.imageSearch)];
      if (match) applyImageGuess(match.ocrText || "");
      return;
    }
    const versions = event.target.closest("[data-image-versions]");
    if (versions) {
      const match = state.imageMatches[Number(versions.dataset.imageVersions)];
      const selected = match?.candidates?.[match.selected];
      if (!match || !selected) return;
      const exactPrints = findImageNameVersions(selected.row);
      match.candidates = exactPrints;
      match.selected = -1;
      els.imageOcrStatus.textContent = `已列出 ${displayedCardName(selected.row)} 的 ${exactPrints.length} 个 CK 版本；请按系列、编号和闪/平确认。`;
      renderImageMatches();
      return;
    }
    const lookup = event.target.closest("[data-image-lookup]");
    if (!lookup) return;
    const index = Number(lookup.dataset.imageLookup);
    const match = state.imageMatches[index];
    const input = els.imageBatchGrid.querySelector(`[data-image-query="${index}"]`);
    if (!match || !input) return;
    const query = input.value.trim();
    match.ocrText = query || match.ocrText;
    match.candidates = findImageCandidates(query);
    match.selected = match.candidates[0]?.exactPrint && match.candidates.length === 1 ? 0 : -1;
    renderImageMatches();
  });
  els.imageExportCodexButton.addEventListener("click", exportCodexImageRequest);
  els.imageImportCodexButton.addEventListener("click", () => els.imageCodexResultInput.click());
  els.imageCodexResultInput.addEventListener("change", () => importCodexImageMatches(els.imageCodexResultInput.files?.[0]));
  els.imageAddAllButton.addEventListener("click", addAllImageMatchesToCart);
}

async function init() {
  if (wantsMoversView()) {
    window.location.replace(LIVE_MOVERS_URL);
    return;
  }
  loadCart();
  loadHistory();
  state.data = await loadData(wantsFullData());
  await applyReservedList(state.data);
  state.fullDataLoaded = state.data.meta?.mode !== "fast";
  const meta = state.data.meta;
  updateMetaLine();
  els.cardCount.textContent = (meta.fullCards || meta.cards).toLocaleString("zh-CN");
  els.sealedCount.textContent = (meta.sealed || 0).toLocaleString("zh-CN");
  els.rate.textContent = Number(meta.usdCny).toFixed(4);
  populateSets();
  populateEditions();
  populateRecentSets();
  restoreDisclosureState();
  readControls();
  bindEvents();
  bindDisclosureState();
  render();
  renderCart();
  renderHistory();
  switchView("query", false);
  loadHareruyaData();
  startCkAutoRefresh();
}

function updateMetaLine() {
  const meta = state.data.meta;
  const generatedCn = Number(meta.generatedCnFilled || 0);
  const generatedLine = generatedCn ? ` ｜ 补充中文 ${generatedCn.toLocaleString("zh-CN")} 张` : "";
  const hareruyaLine = state.hareruyaStatus === "loaded" ? " ｜ 晴屋回收已载入"
    : state.hareruyaStatus === "cached" ? " ｜ 晴屋缓存历史报价"
    : state.hareruyaStatus === "failed" ? " ｜ 晴屋报价加载失败" : " ｜ 晴屋回收加载中";
  const modeLine = meta.mode === "fast"
    ? ` ｜ 快速版 ${Number(meta.cards || 0).toLocaleString("zh-CN")} / 全量 ${Number(meta.fullCards || meta.cards || 0).toLocaleString("zh-CN")} 张`
    : " ｜ 全量版";
  els.metaLine.textContent = `数据时间：${meta.cardKingdomCreatedAt}${modeLine} ｜ 中文未匹配 ${Number(meta.missingCn || 0).toLocaleString("zh-CN")} 张${generatedLine} ｜ 图片缺失 ${Number(meta.missingImage || 0).toLocaleString("zh-CN")} 张${hareruyaLine}`;
  els.fastModeNotice.textContent = meta.mode === "fast"
    ? "先展示高价牌和最近系列；输入牌名、版本或选择系列后，会自动补齐全量结果。"
    : "当前已加载全量数据。";
  if (state.cachedSnapshot) els.fastModeNotice.textContent += " 网络更新失败，当前显示已保存的报价快照。";
  els.fullDataButton.disabled = meta.mode !== "fast";
  els.fullDataButton.textContent = meta.mode === "fast" ? "加载全量低价牌" : "已是全量";
}

function loadCart() {
  try {
    const rows = JSON.parse(localStorage.getItem(CART_KEY) || "[]");
    state.cart = new Map(rows.map((row) => [row.key, row]));
  } catch (error) {
    console.warn("Cart not loaded", error);
    state.cart = new Map();
  }
}

function loadHistory() {
  try {
    const rows = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    const limitedRows = Array.isArray(rows) ? rows.slice(0, HISTORY_LIMIT) : [];
    state.history = limitedRows.map(withoutHistoryImage);
    if (limitedRows.some((row) => row && Object.prototype.hasOwnProperty.call(row, "image"))) saveHistory();
  } catch (error) {
    console.warn("History not loaded", error);
    state.history = [];
  }
}

function saveCart() {
  localStorage.setItem(CART_KEY, JSON.stringify([...state.cart.values()]));
}

function saveHistory() {
  localStorage.setItem(HISTORY_KEY, JSON.stringify(state.history.slice(0, HISTORY_LIMIT)));
}

function addHistory(row) {
  if (!row || state.source !== "cards") return;
  const next = historySnapshot(row);
  state.history = [next, ...state.history.filter((item) => item.key !== next.key)].slice(0, HISTORY_LIMIT);
  saveHistory();
  renderHistory();
}

function clearHistory() {
  state.history = [];
  saveHistory();
  renderHistory();
}

function addToCart(row) {
  const key = rowKey(row);
  const current = state.cart.get(key);
  if (current) {
    current.qty += 1;
  } else {
    state.cart.set(key, cartSnapshot(row));
  }
  addHistory(row);
  saveCart();
  renderCart();
  openDisclosure("cart");
  render();
}

function updateCartQty(key, qty) {
  const item = state.cart.get(key);
  if (!item) return;
  const nextQty = Math.max(0, Math.floor(Number(qty || 0)));
  if (nextQty <= 0) {
    state.cart.delete(key);
    state.cartSelected.delete(key);
  } else {
    item.qty = nextQty;
  }
  saveCart();
  renderCart();
  render();
}

function removeFromCart(key) {
  state.cart.delete(key);
  state.cartSelected.delete(key);
  saveCart();
  renderCart();
  render();
}

function clearCart() {
  if (!state.cart.size) return;
  if (!window.confirm(`确定清空回收车中的 ${state.cart.size} 种牌吗？`)) return;
  state.cart.clear();
  state.cartSelected.clear();
  saveCart();
  renderCart();
  render();
}

function cartVisibleRows() {
  const query = normalize(state.cartQuery);
  return [...state.cart.values()]
    .filter((row) => !query || normalize([
      row.name,
      row.cn,
      row.edition,
      row.scryfallSetName,
      row.scryfallSet,
      row.collectorNumber,
      row.sku,
    ].join(" ")).includes(query))
    .sort((a, b) => b.cashUsd - a.cashUsd);
}

function removeSelectedCart() {
  const keys = [...state.cartSelected].filter((key) => state.cart.has(key));
  if (!keys.length) return;
  if (!window.confirm(`确定移除已选的 ${keys.length} 种牌吗？`)) return;
  for (const key of keys) state.cart.delete(key);
  state.cartSelected.clear();
  saveCart();
  renderCart();
  render();
}

function renderCart() {
  const allRows = [...state.cart.values()].sort((a, b) => b.cashUsd - a.cashUsd);
  const rows = cartVisibleRows();
  const totalQty = allRows.reduce((sum, row) => sum + Number(row.qty || 0), 0);
  const totalCash = allRows.reduce((sum, row) => sum + Number(row.qty || 0) * Number(row.cashUsd || 0), 0);
  const totalCredit = allRows.reduce((sum, row) => sum + Number(row.qty || 0) * Number(row.creditUsd || 0), 0);
  const totalRetail = allRows.reduce((sum, row) => sum + Number(row.qty || 0) * Number(row.retailUsd || 0), 0);
  const selectedCount = [...state.cartSelected].filter((key) => state.cart.has(key)).length;
  const allVisibleSelected = rows.length > 0 && rows.every((row) => state.cartSelected.has(row.key));
  els.cartSummary.textContent = `${allRows.length.toLocaleString("zh-CN")} 种 / ${totalQty.toLocaleString("zh-CN")} 张 / 现金 ${moneyUsd(totalCash)} (${pct(valueRatio(totalCash, totalRetail))}) / 积分 ${moneyUsd(totalCredit)} (${pct(valueRatio(totalCredit, totalRetail))}) / CK售价 ${moneyUsd(totalRetail)}`;
  els.cartEmpty.hidden = allRows.length !== 0;
  els.cartTableWrap.hidden = allRows.length === 0;
  els.exportCartButton.disabled = allRows.length === 0;
  els.clearCartButton.disabled = allRows.length === 0;
  els.cartSelectVisible.checked = allVisibleSelected;
  els.cartSelectVisible.indeterminate = selectedCount > 0 && !allVisibleSelected;
  els.removeSelectedCartButton.disabled = selectedCount === 0;
  els.cartSelectionSummary.textContent = allRows.length ? `显示 ${rows.length}/${allRows.length} 种 · 已选 ${selectedCount} 种` : "";

  const frag = document.createDocumentFragment();
  for (const row of rows) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="cart-check-col"><input class="cart-select" data-key="${row.key}" type="checkbox" aria-label="选择 ${escapeHtml(row.name)}" ${state.cartSelected.has(row.key) ? "checked" : ""}></td>
      <td><strong>${row.name}</strong><br><span>${row.cn || ""}${row.foil ? " / Foil" : ""}</span></td>
      <td>${row.edition || "-"}<br><span>${String(row.scryfallSet || "").toUpperCase()}${row.collectorNumber ? ` #${row.collectorNumber}` : ""}${row.scryfallSetName ? ` · ${row.scryfallSetName}` : ""}</span></td>
      <td>${row.collectorNumber || "-"}<br><span>${row.sku || ""}</span></td>
      <td><input class="cart-qty" data-key="${row.key}" type="number" min="0" step="1" value="${row.qty}"></td>
      <td>${moneyUsd(row.cashUsd)}<br><span>积分 ${moneyUsd(row.creditUsd)}</span></td>
      <td><button class="remove-cart" data-key="${row.key}" type="button">移除</button></td>
    `;
    frag.appendChild(tr);
  }
  els.cartRows.replaceChildren(frag);
}

function renderHistory() {
  const rows = state.history || [];
  els.historySummary.textContent = rows.length
    ? `最近 ${rows.length.toLocaleString("zh-CN")} 条`
    : "最近看过的单卡会显示在这里";
  els.historyEmpty.hidden = rows.length !== 0;
  els.historyRows.hidden = rows.length === 0;
  els.clearHistoryButton.disabled = rows.length === 0;

  const frag = document.createDocumentFragment();
  for (const row of rows) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "history-item";
    button.dataset.historyKey = row.key;
    const setLine = `${String(row.scryfallSet || "").toUpperCase()}${row.collectorNumber ? ` #${row.collectorNumber}` : ""}${row.scryfallSetName ? ` · ${row.scryfallSetName}` : ""}`;
    button.innerHTML = `
      <strong>${row.name || "-"}</strong>
      <span>${row.cn || ""}${row.foil ? " / Foil" : ""}</span>
      <small>${setLine || row.edition || "-"} · ${moneyUsd(row.cashUsd)}</small>
    `;
    frag.appendChild(button);
  }
  els.historyRows.replaceChildren(frag);
}

function exportCartCsv() {
  const rows = [...state.cart.values()].sort((a, b) => b.cashUsd - a.cashUsd);
  if (!rows.length) return;
  const headers = [
    "英文名",
    "中文名",
    "CK版本",
    "Scryfall系列",
    "系列代码",
    "编号",
    "变体/皮肤",
    "闪卡",
    "数量",
    "现金回收USD",
    "现金回收CNY",
    "现金小计USD",
    "店铺积分USD",
    "店铺积分小计USD",
    "CK正常售价USD",
    "CK正常售价小计USD",
    "现金/售价比例",
    "积分/售价比例",
    "收购数量",
    "发售日",
    "稀有度",
    "Card Kingdom链接",
    "Scryfall链接",
    "SKU",
  ];
  const lines = [headers.map(escapeCsv).join(",")];
  for (const row of rows) {
    const qty = Number(row.qty || 0);
    lines.push([
      row.name,
      row.cn,
      row.edition,
      row.scryfallSetName,
      String(row.scryfallSet || "").toUpperCase(),
      row.collectorNumber,
      row.variation,
      row.foil ? "是" : "否",
      qty,
      row.cashUsd,
      row.cashCny,
      round2(qty * Number(row.cashUsd || 0)),
      row.creditUsd,
      round2(qty * Number(row.creditUsd || 0)),
      row.retailUsd,
      round2(qty * Number(row.retailUsd || 0)),
      valueRatio(row.cashUsd, row.retailUsd),
      valueRatio(row.creditUsd, row.retailUsd),
      row.qtyBuying,
      row.releasedAt,
      row.rarity,
      row.ckUrl,
      row.scryfallUrl,
      row.sku,
    ].map(escapeCsv).join(","));
  }
  const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  link.href = url;
  link.download = `ck_buylist_cart_${stamp}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function showFullDataError(error) {
  console.error(error);
  els.fastModeNotice.textContent = "全量数据加载失败，当前结果不完整；请点击“加载全量低价牌”重试。";
}

function ensureCompleteSearch() {
  if (!state.fullDataLoaded && [els.searchInput, els.printSearchInput, els.setSelect, els.editionSelect].some(el => el.value.trim())) {
    loadFullData().catch(showFullDataError);
  }
}

let fullDataPromise = null;
function loadFullData() {
  if (state.fullDataLoaded) return Promise.resolve();
  if (fullDataPromise) return fullDataPromise;
  fullDataPromise = (async () => {
    els.fullDataButton.disabled = true;
    els.fullDataButton.textContent = "正在补齐全量...";
    els.fastModeNotice.textContent = "正在补齐低价牌，请稍候；当前显示的数量尚不是完整结果。";
    try {
      const data = await loadData(true);
      await applyReservedList(data);
      state.data = data;
      state.fullDataLoaded = true;
      state.ocrIndex = null;
      populateSets();
      populateEditions();
      populateRecentSets();
      readControls();
      updateMetaLine();
      render();
    } finally {
      fullDataPromise = null;
      els.fullDataButton.disabled = state.fullDataLoaded;
      els.fullDataButton.textContent = state.fullDataLoaded ? "已是全量" : "加载全量低价牌";
    }
  })();
  return fullDataPromise;
}

function startCkAutoRefresh() {
  if (!window.CkAutoRefresh) return;
  const defaultStatus = "每小时完整更新 · 涨跌榜每15分钟采样";
  let failed = false;
  const refresh = CkAutoRefresh.create({
    current: () => ({data: state.data, full: state.fullDataLoaded, cached: state.cachedSnapshot}),
    visible: () => !document.hidden,
    busy: () => Boolean(fullDataPromise),
    readVersion: async () => {
      const abort = new AbortController();
      const timeout = setTimeout(() => abort.abort(), 8000);
      try {
        const response = await fetch("./last_update.json", {cache: "no-store", signal: abort.signal});
        if (!response.ok) throw new Error(`CK update check failed: ${response.status}`);
        return await response.json();
      } finally { clearTimeout(timeout); }
    },
    load: async (version, full) => {
      const url = full ? "./data.json.gz" : "./data_fast.json.gz";
      const abort = new AbortController();
      const timeout = setTimeout(() => abort.abort(), full ? 90000 : 45000);
      let raw;
      try {
        raw = await JapanCache.load(url, value => Array.isArray(value?.cards)
          && value.meta?.generatedAt === version.generatedAt
          && (full ? value.meta.mode !== "fast" : value.meta.mode === "fast"), {signal: abort.signal});
      } finally { clearTimeout(timeout); }
      const data = expandPackedData(raw);
      await applyReservedList(data);
      return data;
    },
    apply: data => {
      state.data = data;
      state.cachedSnapshot = false;
      state.ocrIndex = null;
      populateSets();
      populateEditions();
      populateRecentSets();
      readControls();
      updateMetaLine();
      const meta = data.meta;
      els.cardCount.textContent = Number(meta.fullCards || meta.cards || 0).toLocaleString("zh-CN");
      els.sealedCount.textContent = Number(meta.sealed || 0).toLocaleString("zh-CN");
      els.rate.textContent = Number(meta.usdCny).toFixed(4);
      render();
      void loadHareruyaData();
    },
    onError: () => {
      failed = true;
      els.dataRefreshStatus.textContent = "暂时无法自动更新，保留当前数据";
    },
  });
  const check = async () => {
    const result = await refresh.check();
    if (result.status === "updated") {
      failed = false;
      els.dataRefreshStatus.textContent = "数据已自动更新 · 已保留筛选条件";
    } else if (result.status === "current" && failed) {
      failed = false;
      els.dataRefreshStatus.textContent = defaultStatus;
    }
  };
  setInterval(check, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) void check(); });
  window.addEventListener("online", () => { void check(); });
  void check();
}

init().catch((err) => {
  console.error(err);
  els.metaLine.textContent = "数据加载失败，请确认 data.json 与 index.html 在同一目录，并通过本地服务器打开。";
});

async function loadData(full = false) {
  const fastName = full ? "data.json.gz" : "data_fast.json.gz";
  const url = `./${fastName}`;
  try {
    els.metaLine.textContent = full ? "正在加载全量压缩数据..." : "正在加载快速数据...";
    const data = await JapanCache.load(url, data => Array.isArray(data.cards) && data.meta);
    state.cachedSnapshot = false;
    return expandPackedData(data);
  } catch (error) {
    const saved = await JapanCache.read(url);
    if (saved && Array.isArray(saved.cards) && saved.meta) {
      state.cachedSnapshot = true;
      return expandPackedData(saved);
    }
    console.warn("Falling back to uncompressed data.json", error);
  }
  els.metaLine.textContent = "正在加载完整数据...";
  const response = await fetch("./data.json", { cache: "no-cache" });
  if (!response.ok) throw new Error(`data fetch failed: ${response.status}`);
  return await response.json();
}

async function applyReservedList(data) {
  try {
    const response = await fetch(`./reserved_prints.json?v=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) throw new Error(`reserved list fetch failed: ${response.status}`);
    const printIds = (await response.json()).printIds || {};
    for (const row of data.cards || []) {
      row.reserved = Boolean(row.reserved || printIds[row.scryfallId]);
    }
  } catch (error) {
    console.warn("Reserved List data not loaded", error);
  }
}

let hareruyaPromise = null;
function loadHareruyaData() {
  if (hareruyaPromise) return hareruyaPromise;
  const previous = state.hareruya;
  state.hareruyaStatus = "loading";
  hareruyaPromise = (async () => {
    const feedUrl = "./hareruya_opportunities.json";
    const catalogUrl = "./hareruya_opportunity_catalog.json.gz";
    try {
      const feed = await JapanCache.load(feedUrl, data => Boolean(data.meta?.catalog));
      const catalog = await JapanCache.load(catalogUrl, data => Array.isArray(data.items) && data.meta);
      state.hareruya = CkHareruya.buildIndex(catalog, feed.meta);
      state.hareruyaStatus = "loaded";
    } catch (error) {
      console.warn("Hareruya reference data not loaded", error);
      state.hareruya = previous;
      if (!state.hareruya) {
        try {
          const feed = await JapanCache.read(feedUrl), catalog = await JapanCache.read(catalogUrl);
          state.hareruya = CkHareruya.buildIndex(catalog, feed?.meta);
        } catch { /* A mixed or missing cached batch must not produce a quote. */ }
      }
      state.hareruyaStatus = state.hareruya ? "cached" : "failed";
    } finally {
      hareruyaPromise = null;
      if (state.data) { updateMetaLine(); render(); }
    }
  })();
  return hareruyaPromise;
}

async function loadJsonMaybeGzip(baseName) {
  const stamp = Date.now();
  try {
    return await loadGzipJson(`./${baseName}.gz?v=${stamp}`, `${baseName}.gz`);
  } catch (error) {
    console.warn(`${baseName}.gz not loaded, trying plain json`, error);
  }
  const response = await fetch(`./${baseName}?v=${stamp}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`${baseName} fetch failed: ${response.status}`);
  return await response.json();
}

async function loadGzipJson(url, label) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error(`${label} fetch failed: ${response.status}`);
  if ("DecompressionStream" in window && response.body) {
    try {
      const stream = response.clone().body.pipeThrough(new DecompressionStream("gzip"));
      return await new Response(stream).json();
    } catch (error) {
      console.warn(`${label} native gzip decode failed, trying pako`, error);
    }
  }
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) {
    return JSON.parse(new TextDecoder("utf-8").decode(bytes));
  }
  await ensurePako();
  return JSON.parse(window.pako.inflate(bytes, { to: "string" }));
}

async function ensurePako() {
  if (window.pako && typeof window.pako.inflate === "function") return;
  await loadScript("./pako_inflate.min.js?v=20260706-pako");
  if (!window.pako || typeof window.pako.inflate !== "function") {
    throw new Error("本地 gzip 解压库未加载");
  }
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if ([...document.scripts].some((script) => script.src === src)) {
      resolve();
      return;
    }
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.onload = resolve;
    script.onerror = reject;
    document.head.appendChild(script);
  });
}

function pickCardNameFromOcr(text) {
  const lines = String(text || "")
    .split(/\n+/)
    .map((line) => line.trim())
    .filter((line) => /^[A-Za-z0-9,'’\-: ]{3,}$/.test(line))
    .filter((line) => !/^(legendary|creature|artifact|instant|sorcery|enchantment|land|planeswalker)\b/i.test(line));
  return lines[0] || "";
}

function ocrNameLines(...sources) {
  const lines = [];
  for (const source of sources) {
    for (const line of String(source || "").split(/\n+/)) {
      const cleaned = cleanOcrText(line);
      if (cleaned.length >= 3) lines.push(cleaned);
    }
  }
  return [...new Set(lines)];
}

function ocrTokens(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[’']/g, "")
    .split(/[^a-z0-9]+/)
    .filter((token) => token.length >= 3)
    .filter((token) => !["the", "and", "with", "this", "that", "from", "card", "artifact", "creature", "instant", "sorcery", "enchantment", "legendary", "land"].includes(token));
}

function cleanOcrText(text) {
  return String(text || "")
    .replace(/\b\d{1,4}(?:[.,]\d{1,2})?\b/g, " ")
    .replace(/[^A-Za-z0-9,'’#\-\n ]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function ocrNamesForRow(row) {
  return [...new Set([row?.name, row?.flavorName, row?.variation]
    .map((value) => String(value || "").trim())
    .filter(Boolean))];
}

function displayedCardName(row) {
  const printed = String(row?.flavorName || row?.variation || "").trim();
  return printed || String(row?.name || "").trim();
}

function escapeHtml(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function makeOcrIndex() {
  if (state.ocrIndex?.data === state.data) return state.ocrIndex;
  const tokenMap = new Map();
  const printMap = new Map();
  const names = new Map();
  for (const row of state.data.cards || []) {
    for (const token of new Set(ocrNamesForRow(row).flatMap(ocrTokens))) {
      const list = tokenMap.get(token) || [];
      list.push(row);
      tokenMap.set(token, list);
    }
    const set = normalize(row.scryfallSet).toUpperCase();
    const number = normalize(row.collectorNumber).toUpperCase();
    if (set && number) printMap.set(`${set}|${number}`, row);
    const nameKey = normalize(displayedCardName(row));
    if (nameKey && !names.has(nameKey)) names.set(nameKey, row);
  }
  state.ocrIndex = { data: state.data, tokenMap, printMap, names, tokenKeys: [...tokenMap.keys()], nearTokenCache: new Map() };
  return state.ocrIndex;
}

function diceSimilarity(left, right) {
  if (!left || !right) return 0;
  if (left.includes(right) || right.includes(left)) return Math.min(left.length, right.length) / Math.max(left.length, right.length);
  const grams = (value) => {
    const next = new Map();
    for (let index = 0; index < value.length - 1; index += 1) {
      const gram = value.slice(index, index + 2);
      next.set(gram, (next.get(gram) || 0) + 1);
    }
    return next;
  };
  const a = grams(left);
  const b = grams(right);
  let shared = 0;
  for (const [gram, count] of a) shared += Math.min(count, b.get(gram) || 0);
  return (2 * shared) / Math.max(1, left.length + right.length - 2);
}

function extractPrintHints(text) {
  const raw = String(text || "").toUpperCase();
  const hints = [];
  const matches = raw.matchAll(/\b([A-Z]{2,6})\s*#?\s*(\d{1,4}[A-Z]?)\b/g);
  for (const match of matches) hints.push({ set: match[1], number: match[2].replace(/^0+(?=\d)/, "") });
  return hints;
}

function nearestOcrTokens(token, index) {
  if (!token || index.tokenMap.has(token)) return [token];
  if (index.nearTokenCache.has(token)) return index.nearTokenCache.get(token);
  const threshold = token.length <= 3 ? 0.5 : 0.64;
  const matches = index.tokenKeys
    .filter((candidate) => Math.abs(candidate.length - token.length) <= 3)
    .map((candidate) => ({ candidate, score: diceSimilarity(token, candidate) }))
    .filter((item) => item.score >= threshold)
    .sort((left, right) => right.score - left.score)
    .slice(0, 3)
    .map((item) => item.candidate);
  index.nearTokenCache.set(token, matches);
  return matches;
}

function findImageCandidates(rawText, titleText = "") {
  const index = makeOcrIndex();
  const lines = ocrNameLines(titleText, rawText);
  const fallbackLine = cleanOcrText(pickCardNameFromOcr(titleText) || titleText || rawText);
  if (fallbackLine) lines.push(fallbackLine);
  const compactLines = [...new Set(lines.map(normalize).filter(Boolean))];
  const tokenSet = new Set(lines.flatMap(ocrTokens));
  for (const token of [...tokenSet]) {
    // Tesseract commonly reads a trailing apostrophe as "s" (Stormchaser's
    // becomes Stormchasers).  Keep both forms for name matching.
    if (token.length >= 5 && token.endsWith("s")) tokenSet.add(token.slice(0, -1));
  }
  const pool = new Set();
  for (const token of tokenSet) {
    for (const row of index.tokenMap.get(token) || []) pool.add(row);
    if (!index.tokenMap.has(token)) {
      for (const nearest of nearestOcrTokens(token, index)) {
        for (const row of index.tokenMap.get(nearest) || []) pool.add(row);
      }
    }
  }
  for (const hint of extractPrintHints(rawText)) {
    const exact = index.printMap.get(`${hint.set}|${hint.number}`);
    if (exact) pool.add(exact);
  }
  for (const compact of compactLines) {
    const exact = index.names.get(compact);
    if (exact) pool.add(exact);
  }
  // Tesseract commonly joins a short title into one token, such as
  // "Summoner'sPact".  Use the compact title only as a fallback so this
  // remains bounded even with the full CK catalogue loaded.
  if (!pool.size) {
    for (const [nameKey, row] of index.names) {
      if (nameKey.length < 6) continue;
      if (compactLines.some((compact) => compact.includes(nameKey) || nameKey.includes(compact))) pool.add(row);
    }
  }
  const ranked = [...pool].map((row) => {
    const rowNames = ocrNamesForRow(row);
    const rowTokens = [...new Set(rowNames.flatMap(ocrTokens))];
    const tokenScores = rowTokens.map((rowToken) => Math.max(...[...tokenSet].map((token) => diceSimilarity(rowToken, token))));
    const hits = tokenScores.filter((score) => score >= 0.64).length;
    const exactHits = rowTokens.filter((rowToken) => tokenSet.has(rowToken)).length;
    const tokenScore = rowTokens.length ? tokenScores.reduce((sum, score) => sum + score, 0) / rowTokens.length : 0;
    const nameScore = Math.max(...rowNames.flatMap((name) => compactLines.map((compact) => diceSimilarity(normalize(name), compact))));
    const queryCoverage = Math.max(0, ...lines.map((line) => {
      const lineTokens = ocrTokens(line);
      if (!lineTokens.length) return 0;
      const queryTokenScores = lineTokens.map((token) => Math.max(...rowTokens.map((rowToken) => diceSimilarity(token, rowToken))));
      return queryTokenScores.filter((score) => score >= 0.8).length / queryTokenScores.length;
    }));
    const hintScore = extractPrintHints(rawText).some((hint) => normalize(row.scryfallSet).toUpperCase() === hint.set && normalize(row.collectorNumber).toUpperCase() === hint.number) ? 1 : 0;
    const exactTokenScore = rowTokens.length ? exactHits / rowTokens.length : 0;
    // Favour the full printed title and coverage of the OCR query.  Otherwise
    // a generic one-word card such as Island or Pool can outrank a precise
    // Universes Beyond title simply because it has fewer tokens.
    return { row, score: hintScore ? 3 : (exactTokenScore * 0.45 + tokenScore * 0.4 + nameScore * 0.95 + queryCoverage * 0.7), tokenHits: hits, exactTokenScore, queryCoverage, nameScore, nameTokenCount: rowTokens.length, exactPrint: hintScore > 0 };
  }).filter((item) => item.score >= 0.62).sort((a, b) => b.score - a.score);

  // Rank card *names* first.  A high-priced printing must never push a better
  // OCR name out of the visible choices merely because it has many variants.
  const bestByName = new Map();
  for (const item of ranked) {
    const key = normalize(displayedCardName(item.row));
    if (!bestByName.has(key)) bestByName.set(key, item);
  }
  // Keep several *names*, not merely several printings of the strongest name.
  // Handwritten price marks often make one title token ambiguous; hiding the
  // next OCR name would make a correct manual confirmation impossible.
  return [...bestByName.values()]
    .sort((left, right) => Number(right.exactPrint) - Number(left.exactPrint) || right.score - left.score || Number(right.row.cashUsd || 0) - Number(left.row.cashUsd || 0))
    .slice(0, 6);
}

function findImageNameVersions(sourceRow) {
  const key = normalize(displayedCardName(sourceRow));
  if (!key) return [];
  const rows = (state.data?.cards || [])
    .filter((row) => normalize(displayedCardName(row)) === key)
    .sort((left, right) => String(right.releasedAt || "").localeCompare(String(left.releasedAt || ""))
      || String(left.scryfallSet || "").localeCompare(String(right.scryfallSet || ""))
      || String(left.collectorNumber || "").localeCompare(String(right.collectorNumber || ""))
      || Number(!!right.foil) - Number(!!left.foil));
  return rows
    .filter((row, position) => rows.findIndex((candidate) => rowKey(candidate) === rowKey(row)) === position)
    .slice(0, 80)
    // This list is shown only after the user explicitly chose its card name.
    // Selecting one item from it is the user's exact-print confirmation.
    .map((row) => ({ row, score: 0, tokenHits: 0, exactTokenScore: 0, nameTokenCount: 0, exactPrint: true }));
}

function parseImageLayout(value, width, height) {
  const match = String(value || "").match(/^(\d)x(\d)$/);
  if (match) return { rows: Number(match[1]), cols: Number(match[2]) };
  const ratio = width / Math.max(1, height);
  if (ratio >= 1.18) return { rows: 3, cols: 5 };
  if (ratio >= 0.9) return { rows: 3, cols: 4 };
  return { rows: 3, cols: 3 };
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(url);
      resolve(image);
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("图片无法读取"));
    };
    image.src = url;
  });
}

function redReducedCanvas(image, sourceX, sourceY, sourceWidth, sourceHeight) {
  const scale = Math.min(2.2, 760 / Math.max(1, sourceWidth));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(80, Math.round(sourceWidth * scale));
  canvas.height = Math.max(100, Math.round(sourceHeight * scale));
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(image, sourceX, sourceY, sourceWidth, sourceHeight, 0, 0, canvas.width, canvas.height);
  const imageData = context.getImageData(0, 0, canvas.width, canvas.height);
  const pixels = imageData.data;
  for (let index = 0; index < pixels.length; index += 4) {
    const red = pixels[index];
    const green = pixels[index + 1];
    const blue = pixels[index + 2];
    if (red > 105 && red > green * 1.24 && red > blue * 1.22) {
      // Handwritten red price marks are much stronger than the printed card art.
      // Preserve surrounding colour so the title bar remains readable to OCR.
      pixels[index] = 255;
      pixels[index + 1] = 255;
      pixels[index + 2] = 255;
      continue;
    }
    const grey = Math.max(0, Math.min(255, (red * 0.299 + green * 0.587 + blue * 0.114 - 92) * 1.72 + 118));
    pixels[index] = grey;
    pixels[index + 1] = grey;
    pixels[index + 2] = grey;
  }
  context.putImageData(imageData, 0, 0);
  return canvas;
}

function ocrStrip(cardCanvas, kind) {
  const isTitle = kind === "title";
  const isNarrowTitle = kind === "narrow-title";
  const isFull = kind === "full";
  const sourceY = isNarrowTitle ? Math.round(cardCanvas.height * 0.025) : isTitle ? Math.round(cardCanvas.height * 0.035) : isFull ? Math.round(cardCanvas.height * 0.025) : Math.round(cardCanvas.height * 0.84);
  const sourceHeight = isNarrowTitle ? Math.round(cardCanvas.height * 0.16) : isTitle ? Math.round(cardCanvas.height * 0.24) : isFull ? Math.round(cardCanvas.height * 0.95) : Math.round(cardCanvas.height * 0.14);
  const sourceX = Math.round(cardCanvas.width * 0.025);
  const sourceWidth = Math.round(cardCanvas.width * 0.95);
  const scale = isFull ? 1.4 : isNarrowTitle ? 4 : 3;
  const canvas = document.createElement("canvas");
  canvas.width = sourceWidth * scale;
  canvas.height = sourceHeight * scale;
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(cardCanvas, sourceX, sourceY, sourceWidth, sourceHeight, 0, 0, canvas.width, canvas.height);
  return canvas;
}

function rotateCanvas(cardCanvas, clockwise = true) {
  const canvas = document.createElement("canvas");
  canvas.width = cardCanvas.height;
  canvas.height = cardCanvas.width;
  const context = canvas.getContext("2d");
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate((clockwise ? 1 : -1) * Math.PI / 2);
  context.drawImage(cardCanvas, -cardCanvas.width / 2, -cardCanvas.height / 2);
  return canvas;
}

function needsExtraTitlePass(candidates) {
  const best = candidates[0];
  return !best || (!best.exactPrint && (best.nameScore || 0) < 0.72 && (best.queryCoverage || 0) < 0.62);
}

function makeImageCrops(image) {
  const { rows, cols } = parseImageLayout(els.imageLayout.value, image.naturalWidth, image.naturalHeight);
  // Desk photos leave wider horizontal gaps than vertical gaps.  Keep each
  // crop within its grid cell so a neighbouring title cannot pollute OCR.
  // A phone above a 3 x 5 binder page produces horizontal perspective: the
  // right-most column is visually closer to the centre than a full-frame grid
  // assumes.  These bounds align the card centres before the per-cell inset.
  const deskPhoto = rows === 3 && cols === 5 && image.naturalWidth / Math.max(1, image.naturalHeight) >= 1.18;
  const x0 = image.naturalWidth * (deskPhoto ? 0.09 : 0.075);
  const y0 = image.naturalHeight * 0.07;
  const totalWidth = image.naturalWidth * (deskPhoto ? 0.82 : 0.85);
  const totalHeight = image.naturalHeight * 0.88;
  const cellWidth = totalWidth / cols;
  const cellHeight = totalHeight / rows;
  const crops = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const insetX = cellWidth * (deskPhoto ? 0.04 : 0.095);
      const insetY = cellHeight * 0.02;
      // The supplied 3 x 5 desk photos have a mild keystone perspective: the
      // last three columns sit progressively left of a uniform grid.  Align
      // their centres before applying the same per-cell crop margin.
      const deskCenters = [0.17, 0.337, 0.489, 0.644, 0.795];
      const sourceX = deskPhoto
        ? image.naturalWidth * deskCenters[col] - (cellWidth - insetX * 2) / 2
        : x0 + col * cellWidth + insetX;
      const sourceY = y0 + row * cellHeight + insetY;
      const sourceWidth = cellWidth - insetX * 2;
      const sourceHeight = cellHeight - insetY * 2;
      const cardCanvas = redReducedCanvas(image, sourceX, sourceY, sourceWidth, sourceHeight);
      crops.push({ index: crops.length, canvas: cardCanvas, preview: cardCanvas.toDataURL("image/jpeg", 0.82) });
    }
  }
  return { rows, cols, crops };
}

async function ensureFullDataForImage() {
  if (state.fullDataLoaded) return;
  els.imageOcrStatus.textContent = "正在加载全量牌库，用于精确匹配版本...";
  await loadFullData();
}

function imageCandidateLabel(item) {
  const row = item.row;
  const finish = row.foil ? "闪" : "平";
  const printed = displayedCardName(row);
  const oracle = printed === row.name ? "" : ` (${row.name})`;
  return `${printed}${oracle} · ${String(row.scryfallSet || "-").toUpperCase()} #${row.collectorNumber || "-"} · ${finish} · ${moneyUsd(row.cashUsd)}`;
}

function renderImageMatches() {
  const resolved = state.imageMatches.filter((match) => {
    const selected = match.candidates?.[match.selected];
    return !!selected?.exactPrint;
  }).length;
  els.imageBatchResults.hidden = state.imageMatches.length === 0;
  els.imageBatchTitle.textContent = `已确认精确版本：${resolved}/${state.imageMatches.length} 张`;
  els.imageBatchSummary.textContent = "OCR 牌名候选不等于版本确认；只加入你确认过的精确版本";
  els.imageAddAllButton.disabled = resolved === 0;
  const fragment = document.createDocumentFragment();
  state.imageMatches.forEach((match, index) => {
    const node = document.createElement("article");
    node.className = "image-match";
    const selected = match.selected >= 0 ? match.candidates[match.selected] : null;
    const options = [`<option value="">请选择牌名 / 精确版本</option>`, ...match.candidates.map((item, candidateIndex) => `<option value="${candidateIndex}" ${candidateIndex === match.selected ? "selected" : ""}>${escapeHtml(imageCandidateLabel(item))}</option>`)].join("");
    const versionButton = selected && !selected.exactPrint
      ? `<button type="button" class="image-versions" data-image-versions="${index}">查看 ${escapeHtml(displayedCardName(selected.row))} 的全部 CK 版本</button>`
      : "";
    node.innerHTML = `
      <img src="${match.preview}" alt="照片切图 ${index + 1}">
      <div class="image-match-body">
        <strong>第 ${index + 1} 张</strong>
        <small>${match.ocrText ? `OCR：${match.ocrText.slice(0, 70)}` : "未读到可用文字"}</small>
        <div class="image-match-lookup"><input data-image-query="${index}" type="search" value="${escapeHtml(match.ocrText || "")}" placeholder="可改成准确英文牌名"><button type="button" class="image-search" data-image-lookup="${index}">匹配</button></div>
        ${match.candidates.length ? `<select data-image-match="${index}">${options}</select><div class="image-match-meta">${selected ? `${selected.row.cn || "未匹配中文"} ｜ ${selected.row.edition || "-"}` : "先选 OCR 牌名候选；版本不清晰时，再展开该牌所有 CK 版本确认。"}</div>${versionButton}<button type="button" data-image-add="${index}" ${selected?.exactPrint ? "" : "disabled"}>加入回收车</button>` : `<button type="button" class="image-search" data-image-search="${index}">用 OCR 文本搜索</button>`}
      </div>
    `;
    fragment.appendChild(node);
  });
  els.imageBatchGrid.replaceChildren(fragment);
}

function addImageMatchToCart(index) {
  const match = state.imageMatches[index];
  const selected = match?.candidates?.[match.selected];
  if (!selected?.exactPrint) return;
  addToCart(selected.row);
  els.imageOcrStatus.textContent = `已将第 ${index + 1} 张：${selected.row.name} 加入回收车。`;
}

function addAllImageMatchesToCart() {
  let added = 0;
  for (const match of state.imageMatches) {
    const selected = match.candidates?.[match.selected];
    if (!selected?.exactPrint) continue;
    addToCart(selected.row);
    added += 1;
  }
  els.imageOcrStatus.textContent = `已将 ${added} 张已确认候选加入回收车。请在回收车中核对数量和版本。`;
}

function downloadJson(payload, filename) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function codexCandidateSnapshot(item) {
  const row = item.row;
  return {
    sku: row.sku || "",
    scryfallId: row.scryfallId || "",
    name: row.name || "",
    cn: row.cn || "",
    set: String(row.scryfallSet || "").toUpperCase(),
    setName: row.scryfallSetName || "",
    collectorNumber: row.collectorNumber || "",
    foil: !!row.foil,
    variation: row.flavorName || row.variation || "",
    cashUsd: Number(row.cashUsd || 0),
  };
}

function exportCodexImageRequest() {
  if (!state.imageMatches.length) {
    els.imageOcrStatus.textContent = "请先上传照片，生成格位和 OCR 候选。";
    return;
  }
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const payload = {
    schema: "ck-mtg-codex-image-match-request-v1",
    generatedAt: new Date().toISOString(),
    instructions: "请根据随附原始照片逐格识别牌名。若系列、编号和闪/平都可确认，返回 sku；若只能确认牌名，返回 name，网页会列出该牌全部 CK 版本供用户确认。不要猜测未看清的版本。",
    matches: state.imageMatches.map((match, index) => ({
      index,
      ocrText: match.ocrText || "",
      candidateSkus: match.candidates.map(codexCandidateSnapshot),
    })),
    resultTemplate: {
      schema: "ck-mtg-codex-image-match-result-v1",
      matches: [{ index: 0, sku: "精确的 CK SKU（版本可确认时）", name: "仅能确认牌名时填写", confidence: 0.99, note: "说明从原图确认了牌名或系列、编号与闪/平" }],
    },
  };
  downloadJson(payload, `ck_codex_image_request_${stamp}.json`);
  els.imageOcrStatus.textContent = "已导出请求。把原始照片和这个 JSON 一起交给 Codex；再把返回结果 JSON 导入本页。";
}

function findCodexResultRow(result) {
  const cards = state.data?.cards || [];
  const sku = String(result?.sku || "").trim();
  if (sku) return cards.find((row) => String(row.sku || "").trim() === sku) || null;
  const scryfallId = String(result?.scryfallId || "").trim();
  if (scryfallId) return cards.find((row) => String(row.scryfallId || "").trim() === scryfallId) || null;
  const set = normalize(result?.set || result?.scryfallSet).toUpperCase();
  const collectorNumber = normalize(result?.collectorNumber).toUpperCase();
  if (!set || !collectorNumber) return null;
  const foil = typeof result.foil === "boolean" ? result.foil : null;
  return cards.find((row) => normalize(row.scryfallSet).toUpperCase() === set
    && normalize(row.collectorNumber).toUpperCase() === collectorNumber
    && (foil === null || !!row.foil === foil)) || null;
}

function findCodexNameRows(result) {
  const name = normalize(result?.name || result?.printedName || result?.flavorName);
  if (!name) return [];
  const rows = (state.data?.cards || [])
    .filter((row) => normalize(row.name) === name || normalize(displayedCardName(row)) === name)
    .sort((left, right) => String(right.releasedAt || "").localeCompare(String(left.releasedAt || ""))
      || String(left.scryfallSet || "").localeCompare(String(right.scryfallSet || ""))
      || String(left.collectorNumber || "").localeCompare(String(right.collectorNumber || ""))
      || Number(!!right.foil) - Number(!!left.foil));
  return rows
    .filter((row, position) => rows.findIndex((candidate) => rowKey(candidate) === rowKey(row)) === position)
    .slice(0, 80)
    .map((row) => ({ row, score: 0, tokenHits: 0, exactTokenScore: 0, nameTokenCount: 0, exactPrint: true }));
}

async function importCodexImageMatches(file) {
  if (!file) return;
  if (!state.imageMatches.length) {
    els.imageOcrStatus.textContent = "请先重新上传同一张原始照片，再导入 Codex 结果。";
    els.imageCodexResultInput.value = "";
    return;
  }
  try {
    await ensureFullDataForImage();
    const payload = JSON.parse(await file.text());
    const matches = Array.isArray(payload?.matches) ? payload.matches : null;
    if (!matches || (payload.schema && payload.schema !== "ck-mtg-codex-image-match-result-v1")) {
      throw new Error("不是可识别的 Codex 结果 JSON");
    }
    let matched = 0;
    let nameOnly = 0;
    let skipped = 0;
    for (const result of matches) {
      const index = Number(result?.index);
      const current = state.imageMatches[index];
      const row = Number.isInteger(index) ? findCodexResultRow(result) : null;
      if (!current) {
        skipped += 1;
        continue;
      }
      if (row) {
        const exact = { row, score: 1.2, tokenHits: 0, nameTokenCount: 0, exactPrint: true };
        current.candidates = [exact, ...current.candidates.filter((candidate) => rowKey(candidate.row) !== rowKey(row))];
        current.selected = 0;
        matched += 1;
        continue;
      }
      const namedCandidates = findCodexNameRows(result);
      if (!namedCandidates.length) {
        skipped += 1;
        continue;
      }
      current.candidates = namedCandidates;
      current.selected = -1;
      nameOnly += 1;
    }
    renderImageMatches();
    els.imageOcrStatus.textContent = `Codex 结果已导入：${matched} 张已锁定精确版本，${nameOnly} 张已确认牌名并等待版本确认${skipped ? `，${skipped} 条未匹配到当前 CK 数据` : ""}。`;
  } catch (error) {
    console.error(error);
    els.imageOcrStatus.textContent = `导入失败：${error.message || error}`;
  } finally {
    els.imageCodexResultInput.value = "";
  }
}

function applyImageGuess(guess) {
  const value = String(guess || "").trim();
  if (!value) {
    els.imageOcrStatus.textContent = "请输入牌名再搜索。";
    return;
  }
  els.searchInput.value = value;
  els.typeSelect.value = "cards";
  els.imageOcrStatus.textContent = `按牌名搜索：${value}`;
  state.page = 1;
  readControls();
  render();
}

async function handleImageFile(file) {
  if (!file) return;
  if (!file.type.startsWith("image/")) {
    els.imageOcrStatus.textContent = "请拖入图片文件。";
    return;
  }
  els.imageOcrStatus.textContent = `已收到图片：${file.name || "未命名"}，正在准备多卡识别...`;
  els.imageBatchResults.hidden = true;
  state.imageMatches = [];
  try {
    await ensureFullDataForImage();
    await loadScript("https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js");
    if (!window.Tesseract) throw new Error("Tesseract 未加载");
    const image = await loadImage(file);
    const layout = makeImageCrops(image);
    els.imageOcrStatus.textContent = `已按 ${layout.rows} 行 × ${layout.cols} 张切图，正在识别第 1/${layout.crops.length} 张...`;
    const worker = await window.Tesseract.createWorker("eng", 1);
    try {
      await worker.setParameters({ tessedit_pageseg_mode: "6" });
      for (const crop of layout.crops) {
        els.imageOcrStatus.textContent = `正在识别第 ${crop.index + 1}/${layout.crops.length} 张：牌名...`;
        const titleResult = await worker.recognize(ocrStrip(crop.canvas, "title"));
        const titleText = String(titleResult.data?.text || "");
        let matchTitleText = titleText;
        let rawText = titleText;
        let candidates = findImageCandidates(rawText, titleText);
        if (needsExtraTitlePass(candidates)) {
          els.imageOcrStatus.textContent = `正在识别第 ${crop.index + 1}/${layout.crops.length} 张：精读标题栏...`;
          const narrowResult = await worker.recognize(ocrStrip(crop.canvas, "narrow-title"));
          const narrowText = String(narrowResult.data?.text || "");
          const narrowCandidates = findImageCandidates(`${titleText}\n${narrowText}`, narrowText);
          if ((narrowCandidates[0]?.score || 0) > (candidates[0]?.score || 0)) {
            candidates = narrowCandidates;
            rawText = `${titleText}\n${narrowText}`;
            matchTitleText = narrowText;
          }
        }
        // If the title bar is obscured by a price mark or a foreign-language
        // title, a lower-resolution full-card pass frequently recovers the
        // English rules text or the printed English subtitle.
        if (needsExtraTitlePass(candidates)) {
          els.imageOcrStatus.textContent = `正在识别第 ${crop.index + 1}/${layout.crops.length} 张：补读卡面文字...`;
          const fullResult = await worker.recognize(ocrStrip(crop.canvas, "full"));
          const fullText = String(fullResult.data?.text || "");
          const fallbackCandidates = findImageCandidates(`${titleText}\n${fullText}`, fullText);
          if ((fallbackCandidates[0]?.score || 0) > (candidates[0]?.score || 0)) {
            candidates = fallbackCandidates;
            rawText = `${titleText}\n${fullText}`;
            matchTitleText = fullText;
          }
        }
        // A number of desk photos include a portrait card rotated sideways.
        // Retry its title after a 90 degree rotation only when the normal
        // passes did not produce a reliable printed-name candidate.
        if (needsExtraTitlePass(candidates)) {
          els.imageOcrStatus.textContent = `正在识别第 ${crop.index + 1}/${layout.crops.length} 张：检查横放标题...`;
          for (const clockwise of [true, false]) {
            const rotatedTitle = await worker.recognize(ocrStrip(rotateCanvas(crop.canvas, clockwise), "title"));
            const rotatedText = String(rotatedTitle.data?.text || "");
            const rotatedCandidates = findImageCandidates(`${titleText}\n${rotatedText}`, rotatedText);
            if ((rotatedCandidates[0]?.score || 0) > (candidates[0]?.score || 0)) {
              candidates = rotatedCandidates;
              rawText = `${titleText}\n${rotatedText}`;
              matchTitleText = rotatedText;
            }
          }
        }
        // Bottom set/collector text is useful only after a name candidate exists.
        // It is deliberately not allowed to create a name match by itself.
        if (candidates.length) {
          els.imageOcrStatus.textContent = `正在识别第 ${crop.index + 1}/${layout.crops.length} 张：核对底部编号...`;
          const footerResult = await worker.recognize(ocrStrip(crop.canvas, "footer"));
          rawText = `${titleText}\n${String(footerResult.data?.text || "")}`;
          candidates = findImageCandidates(rawText, matchTitleText);
        }
        const best = candidates[0];
        // A name match is not an exact printing.  Only a readable set + number
        // can select an item automatically; every other version stays explicit.
        const selected = best?.exactPrint ? 0 : -1;
        state.imageMatches.push({ preview: crop.preview, ocrText: cleanOcrText(rawText), titleText: cleanOcrText(titleText), candidates, selected });
        renderImageMatches();
      }
    } finally {
      await worker.terminate();
    }
    const matched = state.imageMatches.filter((match) => match.candidates.length).length;
    els.imageOcrStatus.textContent = `识别完成：${matched}/${layout.crops.length} 张得到候选。逐张确认版本后可加入回收车；未命中的卡可用下方 OCR 文本搜索。`;
  } catch (error) {
    console.error(error);
    els.imageOcrStatus.textContent = `OCR 加载或识别失败：${error.message || error}。当前 file:// 或网络环境可能拦截 OCR 脚本；请用 http://127.0.0.1:8787 打开，或在上方手动输入牌名。`;
  }
}
