(() => {
  const opportunities = document.body.dataset.mode === 'opportunities';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const link = value => /^https?:\/\//.test(value || '') ? esc(value) : '#';
  const fmt = (n, digits = 0) => Number(n || 0).toLocaleString('zh-CN', {maximumFractionDigits: digits});
  const yen = (n, digits = 0) => `¥${fmt(n, digits)}`;
  const signedYen = n => `${n < 0 ? '-' : n > 0 ? '+' : ''}${yen(Math.abs(n), n && Math.abs(n) < .01 ? 4 : 2)}`;
  const time = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false}) : '时间未提供';
  const names = {ck: 'Card Kingdom', hareruya: '晴屋', cardrush: 'Card Rush', bigmagic: 'BIGMAGIC 秋叶原', bigweb_online: 'BIGWEB 线上', toretoku: 'トレトク', dorasuta: '龙星 Dragon Star'};
  const languages = {EN: '英文', JP: '日文', JA: '日文', ZH: '中文', 'ZH-CN': '简体中文', 'ZH-TW': '繁体中文', CN: '简体中文', TW: '繁体中文', IT: '意大利文', FR: '法文', DE: '德文', ES: '西班牙文', PT: '葡萄牙文', RU: '俄文', KO: '韩文', PHY: '非瑞克西亚文', other: '其他语言', unknown: '语言待确认'};
  const finishes = {nonfoil: '非闪', foil: '普通闪卡', etched: '蚀刻闪', halofoil: 'Halo 光环闪', surgefoil: 'Surge 浪涌闪', galaxyfoil: 'Galaxy 银河闪', confettifoil: 'Confetti 碎纸闪', raisedfoil: 'Raised 浮雕闪', texturedfoil: 'Textured 纹理闪', neonink: 'Neon 霓虹墨', gilded: 'Gilded 镀金闪', stepandcompleat: 'Step-and-Compleat 闪', poolpartyfoil: 'Pool Party 闪', gleaminggold: 'Gleaming Gold 金闪', ripplefoil: 'Ripple 波纹闪', silverfoil: 'Silver Screen 银幕闪', firstplacefoil: "First Place 冠军闪", fracturefoil: "Fracture 碎裂闪", manafoil: "Mana 法术力闪", chocobotrackfoil: "Chocobo Track 陆行鸟闪", oilslick: "Oil Slick 油膜闪", emblemfoil: "Emblem 徽记闪", facetfoil: "Facet 切面闪", dragonscalefoil: "Dragonscale 龙鳞闪", cosmicfoil: "Cosmic 宇宙闪", singularityfoil: "Singularity 奇点闪", doublerainbowfoil: "Double Rainbow 双彩虹闪", outofsightfoil: "Out of Sight 隐形工艺", special: '特殊工艺', unknown: '闪别待核对', not_applicable: '不适用'};
  const conditions = {NM: 'NM / 美品', NM_RANGE: 'NM～NM- / 需验品', PLD: 'PLD / 有磨损', DAMAGED: '重损', SIGNED: '签名', mixed: '多种品相', unknown: '品相待确认'};
  const units = {card: '张', box: '盒', pack: '包', set: '套', product: '件', unknown: '件'};
  const DISPLAY_KEY = 'mtg-japan-display-v1';
  const COMPARISON_KEY = 'mtg-ck-hareruya-comparison-v1';
  let comparisonMode = opportunities && document.body.dataset.comparison === 'near95' ? 'near95' : 'profit';
  try {
    const requested = typeof location !== 'undefined' && typeof URLSearchParams !== 'undefined'
      ? new URLSearchParams(location.search).get('comparison') : null;
    if (['near95', 'profit'].includes(requested)) comparisonMode = requested;
    else {
      const saved = localStorage.getItem(COMPARISON_KEY);
      if (['near95', 'profit'].includes(saved)) comparisonMode = saved;
    }
  } catch {}
  const nearComparison = () => opportunities && comparisonMode === 'near95';
  let profitSelection = null, nearSort = 'near';
  let display;
  try { display = MarketCore.displayPreferences(JSON.parse(localStorage.getItem(DISPLAY_KEY) || '{}')); }
  catch { display = MarketCore.displayPreferences(); }
  let payload, manifest, result = [], page = 1, scope = 'all', category = 'card';
  let loadEpoch = 0, directorySaved = false, activeProgress = {loaded: 0, total: 0, failed: [], complete: false, fromSaved: false};
  const searchIndex = new WeakMap();
  let watched;
  try { watched = new Set(JSON.parse(localStorage.getItem('mtg-japan-market-watch') || '[]')); } catch { watched = new Set(); }
  const numeric = (id, fallback = 0) => { const v = Number($(id)?.value ?? fallback); return Number.isFinite(v) ? Math.max(0, v) : fallback; };
  const optionalNumeric = id => { const value = $(id)?.value; return value == null || String(value).trim() === '' ? null : numeric(id); };
  const settings = () => ({feeCny: numeric('feeCny'), taxPercent: numeric('taxPercent'), ckPayout: Math.min(100, numeric('ckPayout', 100))});
  const comparisonReady = () => Array.isArray(payload?.ckHareruyaComparisons)
    && payload.meta?.ckHareruyaComparisonMinRatio === .95;
  const comparisonRows = () => nearComparison() ? comparisonReady() ? payload.ckHareruyaComparisons : [] : payload.items;
  const returnRatio = row => row.buy.priceJpy / row.sale.priceJpy;
  // Classify the published buylist, not every service offered by the brand.
  const channels = {
    hareruya: 'both',
    cardrush: 'store',
    bigmagic: 'store',
    bigmagic_ikebukuro: 'store',
    bigmagic_nagoya: 'store',
    bigmagic_namba: 'store',
    dorasuta_otaroad_mtg: 'store',
    dorasuta: 'mail',
    bigweb_online: 'mail',
    toretoku: 'mail',
    tokyomtg: 'store',
    serra: 'mail',
  };
  const channelLabel = store => ({both: '到店 / 邮寄', store: '到店', mail: '邮寄'})[channels[store]] || '';
  function matchesBuyer(store, selected) {
    if (selected === 'jp-all') return Boolean(channelLabel(store));
    if (selected === 'jp-store' || selected === 'jp-mail') {
      return channels[store] === 'both' || channels[store] === selected.slice(3);
    }
    return !selected || selected === store;
  }
  function compareRoutes(sort) {
    switch (sort) {
      case 'saleDesc': return (a, b) => b.sale.priceJpy - a.sale.priceJpy;
      case 'buyDesc': return (a, b) => b.buy.priceJpy - a.buy.priceJpy;
      case 'near': return (a, b) => Math.abs(returnRatio(a) - 1) - Math.abs(returnRatio(b) - 1)
        || b.calculation.net - a.calculation.net;
      case 'percent': return (a, b) => b.calculation.percent - a.calculation.percent;
      case 'cost': return (a, b) => a.calculation.cost - b.calculation.cost;
      default: return (a, b) => b.calculation.net - a.calculation.net;
    }
  }
  function applyComparisonMode(restoreProfit = false) {
    if (!opportunities) return;
    const near = nearComparison();
    if (near) {
      if (!profitSelection) {
        profitSelection = Object.fromEntries(['seller', 'buyer', 'language', 'sort'].map(id => [id, $(id).value]));
        $('sort').value = nearSort;
      }
      $('seller').value = 'ck'; $('buyer').value = 'hareruya'; $('language').value = 'EN';
    } else if (restoreProfit && profitSelection) {
      for (const [id, value] of Object.entries(profitSelection)) $(id).value = value;
    }
    for (const id of ['seller', 'buyer', 'language']) $(id).disabled = near;
    for (const id of ['minimum', 'minPercent', 'ckPayout']) {
      $(id).disabled = near;
      const field = $(id).closest?.('.field');
      if (field) field.hidden = near;
    }
    for (const button of document.querySelectorAll('button[data-comparison]')) {
      button.setAttribute('aria-pressed', String(button.dataset.comparison === comparisonMode));
    }
    document.body.dataset.comparison = comparisonMode;
  }
  function selectComparison(mode) {
    if (!opportunities || !['near95', 'profit'].includes(mode) || mode === comparisonMode) return;
    const wasNear = nearComparison();
    if (wasNear) nearSort = $('sort').value;
    else profitSelection = Object.fromEntries(['seller', 'buyer', 'language', 'sort'].map(id => [id, $(id).value]));
    comparisonMode = mode;
    if (nearComparison()) $('sort').value = nearSort;
    applyComparisonMode(wasNear);
    try { localStorage.setItem(COMPARISON_KEY, mode); } catch {}
    try {
      const url = new URL(location.href);
      url.searchParams.set('comparison', mode); history.replaceState(null, '', url);
    } catch {}
    page = 1; filter(); renderSources();
  }
  function routeStatus(row) {
    const c = row.calculation;
    return [c.inStock ? '记录有货' : '', ...c.reasons,
      nearComparison() && c.net < 0 ? '费用后为负' : nearComparison() && c.net === 0 ? '费用后持平' : ''].filter(Boolean);
  }
  const shopName = id => names[id] || id;
  const languageCode = MarketCore.languageCode;
  const languageName = value => { const code = languageCode(value); return languages[code] || `其他语言 · ${code}`; };
  const matchesLanguage = (row, selected) => !selected || languageCode(row.language) === languageCode(selected);
  const unitName = (row, quote = {}) => units[quote.unit || row.unit] || quote.unit || row.unit || (MarketCore.productType(row) === 'sealed' ? '件' : '张');
  const finishName = row => finishes[MarketCore.finishOf(row)] || finishes.special;
  const finishKind = row => {
    const finish = MarketCore.finishOf(row);
    return ['foil', 'etched', 'special', 'nonfoil', 'unknown'].includes(finish) ? finish : finish === 'not_applicable' ? 'unknown' : 'special';
  };
  const finishBadge = row => `<span class="tag finish-tag finish-${finishKind(row)}">${esc((finishKind(row) === 'foil' ? '★ ' : finishKind(row) === 'etched' ? '✦ ' : finishKind(row) === 'special' ? '✧ ' : '') + finishName(row))}</span>`;
  const promoType = row => ['prerelease', 'promopack'].includes(row.promoEvidence?.promoType) ? row.promoEvidence.promoType : '';
  const promoBadge = row => {
    const type = promoType(row);
    if (!type || MarketCore.productType(row) === 'sealed') return '';
    const label = type === 'prerelease' ? '售前赛版' : '促销章版';
    return `<span class="tag promo-tag finish-special" data-promo="${type}" title="独立促销版本；闪别另列">${label}</span>`;
  };
  const conditionName = value => conditions[value] || value || conditions.unknown;
  const sourceConditionName = quote => {
    const raw = quote.conditionRaw;
    const labels = typeof raw === 'string' ? [raw] : [raw?.web, raw?.name];
    return labels.find(label => typeof label === 'string' && label.trim())?.trim() || '';
  };
  const quoteConditionName = quote => {
    const raw = sourceConditionName(quote);
    const normalized = quote.condition || 'unknown';
    return conditionName(normalized) + (raw && raw.toUpperCase() !== normalized.toUpperCase() ? ` · 原店 ${raw}` : '');
  };
  const rowCondition = row => {
    if (row.sale) return row.sale.condition;
    const values = new Set((row.quotes || []).map(q => q.condition || 'unknown'));
    return values.size === 1 ? [...values][0] : values.size > 1 ? 'mixed' : row.condition;
  };
  const conditionBadge = (row, quote) => {
    if (MarketCore.productType(row) === 'sealed') return '';
    const normalized = quote.condition || 'unknown', raw = sourceConditionName(quote);
    const distinct = raw && raw.toUpperCase() !== normalized.toUpperCase();
    if (rowCondition(row) !== 'mixed' && !distinct) return '';
    return `<span class="tag condition-badge">${esc(distinct ? `原店 ${raw}` : conditionName(normalized))}</span>`;
  };
  const stock = sale => { const n = MarketCore.saleQuantity({sale}), state = MarketCore.stockState({sale}); return n != null ? n > 0 ? `有货 ${fmt(n)} 张` : '当前缺货' : state === 'in_stock' ? '有货 · 数量未公布' : state === 'out_of_stock' ? '当前缺货' : '库存待确认'; };
  const quota = (row, q) => q.quantity == null ? (q.perCustomerLimit ? `每人每款限 ${fmt(q.perCustomerLimit)} 张 · 总需求未提供` : '回收限额未提供') : Number(q.quantity) === 0 ? '当前暂停回收' : `回收上限 ${fmt(q.quantity)} ${unitName(row, q)}`;
  const matchReason = status => ({finishUnspecified: '闪别未明确', variantUnverified: '特殊版本待核对', specialFinish: '特殊工艺待核对', ambiguousPrint: '存在多个可能版本', conflictingQuotes: '同版本报价存在冲突', nameUnmatched: '牌名待核对', setUnknown: '系列待核对', sourceEditionUnverified: '重印版本待核对', sourceConflict: '原表信息冲突待核对'}[status] || '版本待核对');
  const quoteConflict = q => Boolean(q.quoteConflict || q.opportunityExcludedReason === 'conflictingQuotes');
  const quoteReview = (row, q) => quoteConflict(q) ? `${q.verified ? '版本已核对 · ' : ''}报价冲突 · 不计差价` : q.verified ? '已核对' : MarketCore.productType(row) === 'sealed' ? '原店密封报价' : matchReason(q.matchStatus);
  const documentNote = q => q.sourceFile ? `<small>${esc(q.sourceDocumentDate ? `原表 ${q.sourceDocumentDate}` : '原表日期未明确')}${q.sourcePage ? ` · 第 ${esc(q.sourcePage)} 页` : ''}</small>` : '';
  async function readSaved(url, validate) {
    try { return {data: await JapanCache.load(url, validate), fromSaved: false}; }
    catch (error) {
      const saved = await JapanCache.read(url);
      if (!saved || !validate(saved)) throw error;
      return {data: saved, fromSaved: true};
    }
  }
  const loader = MarketCore.createShardLoader(async shard => {
    const result = await readSaved(shard.url, d => d && Array.isArray(d.items));
    return {...result.data, fromSaved: result.fromSaved};
  });
  function identity(row) {
    const sealed = MarketCore.productType(row) === 'sealed';
    const image = /^https?:\/\//.test(row.image || '') || /^(?:\.\/)?card-images\//.test(row.image || '') ? row.image : '';
    const set = row.set || row.rawSet;
    const secondary = row.cn ? row.name : row.nameJa && row.nameJa !== row.name ? row.nameJa : '';
    return `<div class="identity finish-${finishKind(row)}" data-finish="${finishKind(row)}">${image ? `<img class="card-art ${sealed ? 'sealed-art' : ''}" loading="lazy" data-card-src="${esc(image)}" alt="${esc(row.name || row.nameJa || row.rawName)}">` : '<div class="art-placeholder" aria-hidden="true">暂无<br>原图</div>'}<div class="identity-text"><h2>${esc(row.cn || row.name || row.nameJa || row.rawName || '待核对名称')}</h2>${secondary ? `<p class="cn">${esc(secondary)}</p>` : ''}<div class="tags">${set ? `<span class="tag">${esc(String(set).toUpperCase())}${!sealed && row.collectorNumber ? ` #${esc(row.collectorNumber)}` : ''}</span>` : ''}<span class="tag">${esc(languageName(row.language))}</span>${row.variant ? `<span class="tag">${esc(row.variant)}</span>` : ''}${sealed ? `<span class="tag">密封产品 · 按${esc(unitName(row))}报价</span>` : `${finishBadge(row)}${promoBadge(row)}<span class="tag">${esc(conditionName(rowCondition(row)))}</span>`}</div>${sealed && row.specification ? `<p class="specification">${esc(row.specification)}</p>` : ''}</div></div>`;
  }
  function watchButton(id) {
    return `<button class="watch" data-watch="${esc(id)}" aria-pressed="${watched.has(id)}" aria-label="关注此记录">${watched.has(id) ? '★ 已关注' : '☆ 关注'}</button>`;
  }
  function buyCard(row) {
    const quotes = [...row.quotes].sort((a, b) => b.priceJpy - a.priceJpy);
    const best = Math.max(...quotes.filter(q => !quoteConflict(q) && (q.quantity == null || q.quantity > 0)).map(q => q.priceJpy));
    const sealed = MarketCore.productType(row) === 'sealed';
    return `<article class="quote-card finish-${finishKind(row)}" data-finish="${finishKind(row)}">${identity(row)}<ul class="quote-list">${quotes.map(q => `<li><div><span class="shop-name">${esc(shopName(q.store))}</span><small class="quote-status ${q.failed ? 'warn' : ''}">${q.failed ? '更新异常 · 需重新核价' : '已记录报价'}</small><small>${esc(quota(row, q))}</small>${quoteConflict(q) ? '<span class="tag warn">报价冲突 · 不计差价</span>' : ''}${!sealed && !q.verified ? `<span class="tag warn">${esc(matchReason(q.matchStatus))}</span>` : ''}${!sealed && finishKind(q) !== finishKind(row) ? finishBadge(q) : ''}${!sealed && promoType(q) !== promoType(row) ? promoBadge(q) : ''}${conditionBadge(row, q)}<details class="quote-details"><summary>来源${sealed ? '与规格' : '与品相'}</summary>${!sealed ? `<small>${esc(quoteConditionName(q))}</small>` : '<small>原店密封产品报价</small>'}<small>采集 ${time(q.capturedAt)}</small>${documentNote(q)}</details></div><div><div class="price ${!quoteConflict(q) && q.priceJpy === best ? 'best' : ''}">${yen(q.priceJpy)}${sealed ? `<small>／${esc(unitName(row, q))}</small>` : ''}</div><a href="${link(q.url)}" target="_blank" rel="noreferrer">查看原店报价 ↗</a></div></li>`).join('')}</ul><div class="card-footer"><small class="note">${quotes.some(quoteConflict) ? (quotes.every(q => q.verified) ? '版本已核对 · 报价冲突 · 不计差价' : '原始报价保留 · 报价冲突与待核对项不计差价') : sealed ? '保留原店规格 · 不拆盒换算' : quotes.some(q => !q.verified) ? '原始报价保留 · 待核对项不算差价' : '公开回收参考价'}</small>${watchButton(row.key)}</div></article>`;
  }
  function routeCard(row) {
    const c = row.calculation;
    const original = q => q.currency === 'USD' ? `$${fmt(q.originalPrice, 2)} ≈ ${yen(q.priceJpy, nearComparison() ? 2 : 0)}` : yen(q.priceJpy);
    const ratio = nearComparison() ? `<span class="return-ratio">回收/CK售价 ${fmt(returnRatio(row) * 100, 2)}%</span>` : '';
    return `<article class="route finish-${finishKind(row)}" data-finish="${finishKind(row)}" data-stock="${MarketCore.stockState(row)}">${identity(row)}<div class="step"><span class="step-label">买入 · ${row.sale.condition === 'NM_RANGE' ? 'NM～NM-' : 'NM'} 售价</span><span class="shop-name">${esc(shopName(row.sale.store))}</span><div class="amount">${original(row.sale)}</div><small class="stock-status stock-${MarketCore.stockState(row)}">${stock(row.sale)}</small><small>采集 ${time(row.sale.capturedAt)}</small>${row.sale.retailSource ? `<small>${row.sale.taxIncluded === true ? '含税售价' : '税费口径待核对'}</small>` : ''}<a href="${link(row.sale.url)}" target="_blank" rel="noreferrer">查看商品 ↗</a></div><span class="route-arrow" aria-hidden="true">→</span><div class="step"><span class="step-label">卖出 · NM 现金回收</span><span class="shop-name">${esc(shopName(row.buy.store))}</span>${channelLabel(row.buy.store) ? `<small class="buy-channel">${channelLabel(row.buy.store)}</small>` : ''}<div class="amount">${original(row.buy)}</div><small>${esc(quota(row, row.buy))}</small><small>采集 ${time(row.buy.capturedAt)}</small>${documentNote(row.buy)}<a href="${link(row.buy.url)}" target="_blank" rel="noreferrer">核对回收价 ↗</a></div><div class="spread ${c.net < 0 ? 'net-negative' : c.net === 0 ? 'net-flat' : ''}"><div><span class="step-label">扣已填费用后</span><div class="amount">${signedYen(c.net)}</div><span class="percent">${fmt(c.percent, 1)}% · 约 ${yen(c.net * payload.meta.jpyCny, 2)} 人民币</span>${ratio}</div><div class="route-status ${c.net > 0 && c.inStock && !c.reasons.length ? 'good' : ''}">${esc(routeStatus(row).join(' / '))}${row.buy.store === 'ck' ? ` · CK 按 ${settings().ckPayout}% 估算` : ''}</div>${watchButton(row.id)}</div></article>`;
  }
  function sourceInterrupted(source) {
    const p = source.progress || {};
    return Boolean(source.error || source.status === 'retained' || p.error || ['rejected', 'error', 'paused', 'retained'].includes(p.snapshotState) || ['rejected', 'error', 'paused', 'retained'].includes(p.status));
  }
  function coverageName(source) {
    if (source.catalogCoverage?.reviewedPagesSubset) return '部分报价 · 非完整目录';
    if (source.currentSourceStatus === 'stale' && source.capturedAt) return '历史快照 · ' + time(source.capturedAt);
    if (source.currentSourceStatus === 'blocked') {
      const reason = source.httpStatus === 429 ? '本轮限流' : '访问受限';
      return reason + (source.displayQuotes ? ' · 保留上次报价' : ' · 暂无报价');
    }
    if (source.currentSourceStatus === 'reviewRequired') return '报价表已更新 · 等待核验';
    if (source.coverageStatus === 'blocked' || source.status === 'blocked') return '来源拒绝访问 · 尚未接入';
    if (source.progress?.retainedPreviousPartial) return sourceInterrupted(source) ? '保留上轮 · 刷新待恢复' : '保留上轮 · 正在刷新';
    if (source.catalogCoverage) return sourceInterrupted(source) ? '部分已发布 · 更新待恢复' : source.catalogCoverage.scanFinished ? '分页已扫描 · 完整性未确认' : '部分已发布 · 继续采集';
    if (sourceInterrupted(source)) return source.completedAt || source.progress?.lastSuccess?.completedAt ? '采集待恢复 · 上次完整快照保留' : '采集待恢复';
    const value = source.coverageStatus || source.status;
    if (value === 'publicPdfFiles' && source.pendingDocuments?.length) {
      return `已核 ${fmt(source.documents?.length || 0)} 份 · ${fmt(source.pendingDocuments.length)} 份待核`;
    }
    if (source.id === 'tokyomtg' && source.displayQuotes) return '精选参考价 · 非 NM 认定';
    if (value === 'officialEmpty') return '官方暂未刊登报价';
    if (value === 'publicPdfFiles') return source.skippedCells ? `公开报价表 · ${fmt(source.skippedCells)} 格待核` : '已读取公开报价表';
    if (value === 'blocked') return '来源拒绝访问 · 尚未接入';
    if (['publicCatalogComplete', 'officialPublicLists'].includes(value)) return '已读取全部公开分类';
    if (['collecting', 'in_progress', 'pending'].includes(value)) return '全目录采集中';
    if (['complete', 'full', 'full_catalog'].includes(value)) return '完整公开目录';
    if (value === 'snapshotComplete') return '已纳入完整快照';
    if (['selected', 'curated', 'selected_list'].includes(value)) return '公开精选清单';
    if (value === 'unavailable') return '暂未接入';
    if (value === 'retained') return '更新失败 · 保留上次';
    if (value === 'partial') return '部分覆盖';
    return source.coverage?.includes('精选') || source.coverage?.includes('非闪清单') ? '公开精选清单' : '已发布回收清单';
  }
  function sourceProgress(source) {
    const p = source.progress;
    const coverage = source.catalogCoverage;
    if (coverage) {
      const observed = Number(coverage.observedItems || 0), reported = Number(coverage.reportedItems || 0);
      if (coverage.reviewedPagesSubset) return `本批已核 ${fmt(observed)} 项 · 来源报告 ${fmt(reported)} 项（含密封）`;
      const gap = coverage.scanFinished && Number(coverage.missingItems) > 0 ? ` · 与源站计数相差 ${fmt(coverage.missingItems)} 项` : '';
      return `全目录已读取 ${fmt(observed)} 项${reported ? ` · 来源报告 ${fmt(reported)} 项` : ''}（含密封）${gap}`;
    }
    if (!p) return '';
    const scope = p.categories || p.partitions;
    if (scope) {
      const all = Array.isArray(scope) ? scope : Object.values(scope);
      const selected = all.filter(c => (c.productType || c.type) === (opportunities ? 'card' : category));
      const parts = all.some(c => c.productType || c.type) ? selected : all;
      const items = parts.reduce((n, c) => n + Number(c.totalItems || 0), 0);
      const doneItems = parts.reduce((n, c) => n + Number(c.completedItems || 0), 0);
      const pages = parts.reduce((n, c) => n + Number(c.totalPages || c.pagesTotal || c.pageCount || 0), 0);
      const donePages = parts.reduce((n, c) => n + Number(c.completedPages ?? c.pagesCompleted ?? c.pagesDone ?? (c.nextPage ? c.nextPage - 1 : 0)), 0);
      if (items) return `已读取 ${fmt(doneItems)} / ${fmt(items)} 项${pages ? ` · ${fmt(donePages)} / ${fmt(pages)} 页` : ''}`;
      if (pages) return `已读取 ${fmt(donePages)} / ${fmt(pages)} 页`;
    }
    if (p.totalItems) return `已读取 ${fmt(p.completedItems || 0)} / ${fmt(p.totalItems)} 项`;
    if (p.totalPages || p.pagesTotal) return `已读取 ${fmt(p.completedPages ?? p.pagesCompleted ?? p.pagesDone ?? 0)} / ${fmt(p.totalPages ?? p.pagesTotal)} 页`;
    return '';
  }
  function categoryCount(source) {
    if (opportunities) return Number(source.cardQuotes ?? source.validQuotes ?? source.displayQuotes ?? 0);
    return Number(category === 'sealed' ? source.sealedQuotes || 0 : source.cardQuotes ?? source.displayQuotes ?? 0);
  }
  function renderSources() {
    if (!payload) return;
    $('sources').innerHTML = payload.stores.map(s => {
      const count = categoryCount(s), interrupted = sourceInterrupted(s);
      const noSealed = !opportunities && category === 'sealed' && !count;
      const coverage = noSealed ? `暂无密封公开报价${interrupted ? ` · ${coverageName(s)}` : ''}` : coverageName(s);
      const gap = s.catalogCoverage?.scanFinished && Number(s.catalogCoverage.missingItems) > 0 ? `源站少返回 ${fmt(s.catalogCoverage.missingItems)} 项` : '';
      const warning = interrupted || gap || s.status === 'partial' || ['partial', 'retained', 'collecting', 'pending', 'in_progress'].includes(s.coverageStatus || s.status);
      return `<button class="source-card" data-store="${esc(s.id)}" aria-pressed="${$('buyer').value === s.id}"><span class="shop"><i class="dot ${s.status === 'unavailable' ? 'off' : warning ? 'warn' : ''}"></i>${esc(s.name)}</span><strong>${count ? fmt(count) : noSealed || s.coverageStatus === 'officialEmpty' ? '0' : interrupted ? '待恢复' : /采集中/.test(coverage) ? '采集中' : '—'}</strong><small>${!opportunities && category === 'sealed' ? '条密封产品报价' : '条单卡回收报价'}</small><span class="coverage-badge">${esc(coverage)}</span>${gap ? `<small class="source-gap warn">${esc(gap)}</small>` : ''}${s.retail ? `<small class="retail-coverage">售价 ${fmt(s.retail.quotes)} 条 · 有货 ${fmt(s.retail.inStockQuotes)} 条</small><small>${s.retail.complete ? '售价目录本轮已扫描' : '售价目录分批采集中'}${s.retail.status === 'retained' ? ' · 保留旧报价' : ''}</small>` : ''}</button>`;
    }).join('');
    $('sourceDetails').innerHTML = payload.stores.map(s => `<p class="source-detail"><a href="${link(s.url)}" target="_blank" rel="noreferrer">${esc(s.name)} ↗</a>：${esc(sourceInterrupted(s) ? coverageName(s) : s.coverage || coverageName(s))}。单卡 ${fmt(s.cardQuotes ?? s.displayQuotes ?? 0)} 条，密封 ${fmt(s.sealedQuotes || 0)} 条；${fmt(s.verifiedQuotes || 0)} 条版本已核对${s.uniquePrints != null ? ` · ${fmt(s.uniquePrints)} 个版本` : ''}${s.catalogItems != null ? `，来源目录 ${fmt(s.catalogItems)} 项` : ''}。${sourceProgress(s) ? `${esc(sourceProgress(s))}。` : ''}采集 ${time(s.capturedAt)}${s.sourceUpdatedAt === null ? '；店铺未提供更新时间' : ''}。${s.exclusions ? `排除或未报价 ${fmt(Object.values(s.exclusions).filter(x => typeof x === 'number').reduce((a, b) => a + b, 0))} 项。` : ''}</p>`).join('');
    $('sourceDetails').innerHTML += payload.stores.filter(s => s.retail).map(s => `<p class="source-detail"><a href="${link(s.retail.url)}" target="_blank" rel="noreferrer">${esc(s.name)} 售价 ↗</a>：已收录 ${fmt(s.retail.quotes)} 条售价，其中有货 ${fmt(s.retail.inStockQuotes)} 条、版本核对 ${fmt(s.retail.verifiedQuotes)} 条。${s.retail.scope === 'inStockPublicDirectory' ? '范围：公开有货目录，含不同品相' : '范围：公开销售目录，含不同品相及缺货商品'}。${s.retail.complete ? '本轮选定范围已扫描' : '公开目录仍分批采集'}；采集 ${time(s.retail.capturedAt || s.retail.generatedAt)}${s.retail.status === 'retained' ? '；更新异常，保留旧报价' : ''}。${s.id === 'cardrush' ? 'NM～NM- 为范围品相，回收需验品；' : ''}只把版本、语言、闪别已核对的 NM${s.id === 'cardrush' ? ' 或 NM～NM-' : ''} 商品纳入差价；目录计数不等于正价差数量。</p>`).join('');
    const d = payload.meta?.coverageDiagnostics;
    if (nearComparison()) for (const button of document.querySelectorAll('#sources [data-store]')) button.disabled = true;
    if (d) {
      if (opportunities && $('comparisonCoverage')) $('comparisonCoverage').textContent = `晴屋全部报价 ${fmt(d.hareruyaRows)} 条 → 英文 ${fmt(d.hareruyaEnglishRows)} 条参与 CK 核对 → 已对齐 ${fmt(d.hareruyaVerifiedEnglishRows)} 条，待核对 ${fmt(Math.max(0, (d.hareruyaEnglishRows || 0) - (d.hareruyaVerifiedEnglishRows || 0)))} 条。所有已收录报价均参与比较，保留原采集时间。`;
      $('sourceDetails').innerHTML += `<p class="source-detail">本次输入覆盖：CK 商品 ${fmt(d.ckFullRows)} 条，其中 ${fmt(d.ckMissingIdentity)} 条版本标识待补；晴屋报价记录 ${fmt(d.hareruyaRows)} 条，其中英文 ${fmt(d.hareruyaEnglishRows)} 条、正回收价 ${fmt(d.hareruyaPositiveBuyRows)} 条。晴屋英文匹配目录中 ${fmt(d.hareruyaVerifiedEnglishRows)} 条已核对版本；所有语言合计 ${fmt(d.hareruyaNmRetailRows)} 条记录带 NM 售价。以上是已收到的商品和报价记录，不代表店铺全量；同版本、多店铺报价和正价差路线的数量各不相同。</p>`;
      if (opportunities) $('sourceDetails').innerHTML += nearComparison()
        ? '<p class="source-detail">近价口径：晴屋英文 NM 回收价不低于同版本 CK NM 售价的 95%，正差价、持平及最多 5% 原始负差均保留。比例在运费税费前计算；费用后差额另列，负差不标为盈利。原价、库存与采集时间保留，不保证实时可成交。</p>'
        : '<p class="source-detail">CK 买入 → 晴屋回收按 CK 公开 NM 售价的 100% 作为买入成本；仅同版本、同语言、同闪别且回收价高于买入价的组合显示正价差。缺少版本匹配或售价的记录仍保留在回收目录，不冒充可交易价差。版本核对和价差计算包含历史报价；有货筛选按采集时记录的买入库存判断，不受报价时间限制；不保证实时有货。</p>';
      const c = d.hareruyaCatalogCoverage;
      if (c) {
        const languages = (c.activeLanguages || c.languages || ['EN']).map(lang => ({EN: '英文', JP: '日文'}[lang] || lang)).join('、');
        $('sourceDetails').innerHTML += `<p class="source-detail">晴屋系列目录：${fmt(c.series)} 个系列、${fmt(c.partitions)} 个分区；${fmt(c.completedWithin24Hours)} 个分区在近 24 小时走到末页，${fmt(c.neverCompletedPartitions)} 个尚未完成首次遍历。当前轮转范围为${esc(languages)}回收目录，各语言分别保存进度；累计记录与历史完成次数不能视为当前全店完整覆盖。</p>`;
        const checked = c.verifiedCoverage;
        if (checked) {
          const parts = Object.entries(checked.byLanguage || {}).map(([lang, value]) => `${{EN: '英文', JP: '日文'}[lang] || lang} ${fmt(value.verifiedPartitions)} / ${fmt(value.partitions)}`).join('；');
          $('sourceDetails').innerHTML += `<p class="source-detail">本轮逐页核验：${fmt(checked.verifiedPartitions)} / ${fmt(checked.partitions)} 个分区通过完整性检查${parts ? `（${esc(parts)}）` : ''}；${fmt(checked.unresolvedPartitions)} 个仍待补齐或复核。通过检查需页码连续、报价无遗漏、商品去重后的数量与原站一致；各分区采集时间不同，不代表同一时刻的全店库存。</p>`;
        }
      }
    }
    if (!opportunities) {
      $('cardQuoteCount').textContent = fmt(payload.stores.reduce((n, s) => n + Number(s.cardQuotes ?? s.displayQuotes ?? 0), 0));
      $('sealedQuoteCount').textContent = fmt(payload.stores.reduce((n, s) => n + Number(s.sealedQuotes || 0), 0));
    }
  }
  function populateStores() {
    const current = $('buyer').value;
    for (const source of payload.stores) names[source.id] = source.name;
    const routes = opportunities ? '<optgroup label="日本回收方式"><option value="jp-all">全部日本回收</option><option value="jp-store">日本到店回收</option><option value="jp-mail">日本邮寄回收</option></optgroup>' : '';
    $('buyer').innerHTML = '<option value="">全部回收店铺</option>' + routes + '<optgroup label="按店铺">' +
      payload.stores.map(s => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('') +
      (opportunities ? '<option value="ck">Card Kingdom</option>' : '') + '</optgroup>';
    if ([...$('buyer').options].some(x => x.value === current)) $('buyer').value = current;
    if (opportunities) {
      const seller = $('seller'), selected = seller.value;
      const ids = [...new Set(payload.meta.retailSources || ['ck', 'hareruya', ...payload.items.map(row => row.sale?.store).filter(Boolean)])];
      seller.innerHTML = '<option value="">全部买入店铺</option>' + ids.map(id => `<option value="${esc(id)}">${esc(shopName(id))}</option>`).join('');
      if ([...seller.options].some(x => x.value === selected)) seller.value = selected;
    }
  }
  function populateLanguages() {
    const select = $('language');
    if (!select) return;
    const current = select.value ? languageCode(select.value) : '';
    const codes = new Set(['EN', 'JP', ...[...select.options].map(x => x.value).filter(Boolean).map(languageCode), ...payload.items.map(x => languageCode(opportunities ? x.sale?.language ?? x.language : x.language))]);
    codes.delete(''); codes.delete('unknown');
    select.innerHTML = '<option value="">全部语言</option>' + [...codes].map(code => `<option value="${esc(code)}">${esc(languageName(code))}</option>`).join('') + '<option value="unknown">语言待确认</option>';
    select.value = current;
  }
  function updateStatus() {
    if (!payload) return;
    const updated = payload.meta.calculationMode === 'verifiedCkReprice'
      ? `差价更新 ${time(payload.meta.generatedAt)} · 日本店铺汇总 ${time(payload.meta.sourceSnapshotGeneratedAt)}`
      : `汇总生成 ${time(payload.meta.generatedAt)}`;
    const base = `${directorySaved ? '更新失败，使用已保存目录 · ' : ''}${updated} · ${payload.stores.filter(s => (s.validQuotes ?? s.displayQuotes) > 0).length} 家日本店铺已有报价`;
    $('status').textContent = opportunities ? `${base} · 1 USD ≈ ${fmt(payload.meta.usdJpy, 2)} JPY` : base;
    $('status').classList.toggle('error', directorySaved || Boolean(activeProgress.failed.length));
    if (opportunities && $('comparisonState')) {
      $('comparisonState').hidden = !nearComparison();
      $('comparisonState').textContent = comparisonReady()
        ? '晴屋回收 / CK NM售价 ≥95% · 运费税费另计'
        : '近价批次尚待同步，数量未确认';
    }
    if (!opportunities) {
      const p = activeProgress, store = $('buyer').value;
      const scopeText = store ? shopName(store) : '全部店铺';
      $('loadProgress').hidden = p.complete && !p.fromSaved;
      $('loadProgress').classList.toggle('error', Boolean(p.failed.length));
      $('loadProgress').textContent = p.failed.length ? `${scopeText}有 ${p.failed.length} 个报价分片暂未加载；当前结果不完整，可点“刷新报价”重试。` : p.complete ? '已读取所选范围；部分报价使用本机保存的数据。' : `正在载入${scopeText}的${category === 'sealed' ? '密封产品' : '单卡'}报价：${p.loaded} / ${p.total} 个分片。当前结果尚未完整。`;
      $('resultNote').textContent = p.complete ? (category === 'sealed' ? '已加载所选范围 · 价格按原商品盒 / 包 / 套计算' : '已加载所选范围 · 待核对报价也会保留') : '部分结果 · 所选范围尚未加载完成';
      $('resultLabel').textContent = category === 'sealed' ? '个原店密封商品' : '个版本 / 原店商品';
    }
  }
  function matchesQuery(row, tokens) {
    if (!tokens.length) return true;
    if (!searchIndex.has(row)) searchIndex.set(row, MarketCore.searchText(row));
    const text = searchIndex.get(row); return tokens.every(token => text.includes(token));
  }
  function showBuyerCounts(rows) {
    const counts = new Map();
    for (const row of rows) {
      const {store} = row.buy;
      counts.set(store, (counts.get(store) || 0) + 1);
    }
    for (const option of $('buyer').options) {
      const key = option.value;
      const total = [...counts].reduce((n, [id, count]) => n + (matchesBuyer(id, key) ? count : 0), 0);
      option.label = nearComparison() ? option.textContent : option.textContent + ' · ' + fmt(total) + ' 条';
    }
  }
  function filter() {
    if (!payload) return;
    const tokens = $('search').value.normalize('NFKC').toLowerCase().trim().split(/\s+/).filter(Boolean), buyer = $('buyer').value, sort = $('sort').value;
    const finish = $('finish').value;
    let rows = (opportunities ? comparisonRows() : payload.items).filter(row => matchesQuery(row, tokens));
    if ($('watched').checked) rows = rows.filter(r => watched.has(r.id || r.key));
    if (opportunities) {
      rows = rows.filter(r => (nearComparison() ? MarketCore.eligibleCkHareruyaComparison(r) : MarketCore.eligibleOpportunity(r)) && MarketCore.matchesFinish(r, finish) && (!$('seller').value || r.sale.store === $('seller').value));
      const costs = settings(), minimumNet = numeric('minimum');
      rows = rows.map(r => ({...r, calculation: MarketCore.calculate(r, costs, payload.meta)})).filter(r => Number.isFinite(r.calculation.net) && (nearComparison() || r.calculation.net > minimumNet));
      const filters = {stockFilter: $('stockFilter')?.value || 'all', minStock: numeric('minStock'), language: $('language')?.value || '', minPercent: numeric('minPercent'), ignoreMinimumPercent: nearComparison(), maxCost: optionalNumeric('maxCost')};
      rows = rows.filter(r => MarketCore.matchesOpportunityFilters(r, filters, payload.stores));
      const inScope = r => scope === 'all' || (scope === 'live' ? r.calculation.inStock : !r.calculation.inStock);
      showBuyerCounts(rows.filter(inScope));
      rows = rows.filter(r => matchesBuyer(r.buy.store, buyer));
      const live = rows.filter(r => r.calculation.inStock).length;
      $('scopeAll').textContent = fmt(rows.length); $('scopeLive').textContent = fmt(live); $('scopeReview').textContent = fmt(rows.length - live);
      rows = rows.filter(inScope);
      rows.sort(compareRoutes(sort));
    } else {
      const condition = $('condition').value, lang = $('language').value;
      rows = rows.filter(r => MarketCore.productType(r) === category && matchesLanguage(r, lang));
      rows = rows.map(r => ({...r, quotes: r.quotes.filter(q => (!buyer || q.store === buyer) && (category === 'sealed' || (MarketCore.matchesFinish(q, finish) && (!condition || (q.condition || 'unknown') === condition))) && (category === 'sealed' || !$('verified').checked || q.verified))})).filter(r => r.quotes.length);
      if (category === 'card' && $('multiple').checked) rows = rows.filter(r => new Set(r.quotes.map(q => q.store)).size > 1);
      const max = r => Math.max(...r.quotes.map(q => q.priceJpy));
      rows.sort((a, b) => sort === 'name' ? String(a.name || a.nameJa).localeCompare(String(b.name || b.nameJa)) : sort === 'buyAsc' ? max(a) - max(b) : max(b) - max(a));
    }
    result = rows; page = Math.min(page, Math.max(1, Math.ceil(rows.length / display.pageSize))); render(); updateStatus();
  }
  function render() {
    $('resultCount').textContent = fmt(result.length);
    if (opportunities) {
      const versions = new Set(result.map(r => [r.sale.scryfallId, languageCode(r.sale.language), MarketCore.finishOf(r.sale)].join('|'))).size;
      const label = document.querySelector('.resultbar #resultCount + span');
      if (label) label.textContent = nearComparison() ? '条近价比较' : '条正价差';
      const note = document.querySelector('.resultbar .summary-note');
      if (note) note.textContent = `${fmt(versions)} 个不同版本 · 同一版本可有多条跨店路线`;
    }
    $('results').innerHTML = result.slice((page - 1) * display.pageSize, page * display.pageSize).map(opportunities ? routeCard : buyCard).join('');
    $('empty').hidden = result.length > 0;
    $('empty').querySelector('strong').textContent = nearComparison() && !comparisonReady() ? '近价数据尚待同步' : !opportunities && !activeProgress.complete ? '暂未找到符合条件的记录' : '没有符合条件的记录';
    $('empty').querySelector('span').textContent = !opportunities && !activeProgress.complete ? '报价仍在载入，完整结果会继续更新。' : category === 'sealed' && !opportunities ? '该范围暂未发布密封产品报价，或没有符合筛选的商品。' : '试试减少筛选条件，或切换报价范围。';
    for (const img of $('results').querySelectorAll('[data-card-src]')) CardImages.attach(img, img.dataset.cardSrc);
    for (const el of document.querySelectorAll('[data-page-label]')) el.textContent = `${page} / ${Math.max(1, Math.ceil(result.length / display.pageSize))}`;
    for (const el of document.querySelectorAll('[data-page]')) el.disabled = el.dataset.page === 'prev' ? page === 1 : page * display.pageSize >= result.length;
    $('export').disabled = result.length === 0;
  }
  async function loadSelection() {
    if (!payload || opportunities) return;
    page = 1;
    for (const el of document.querySelectorAll('[data-product]')) el.setAttribute('aria-pressed', String(el.dataset.product === category));
    for (const el of document.querySelectorAll('[data-card-filter]')) el.hidden = category === 'sealed';
    renderSources();
    if (!manifest) { activeProgress = {loaded: 1, total: 1, failed: [], complete: true, fromSaved: directorySaved}; filter(); return; }
    try {
      const chosen = MarketCore.selectShards(manifest, category, $('buyer').value);
      await loader.load(chosen, state => {
        payload.items = state.items; activeProgress = state;
        populateLanguages(); filter();
      });
    } catch (error) {
      activeProgress = {loaded: 0, total: 1, failed: ['manifest'], complete: false, fromSaved: false};
      payload.items = []; filter(); console.error(error);
    }
  }
  async function load() {
    const epoch = ++loadEpoch; loader.cancel();
    $('refresh').disabled = true; $('status').textContent = '正在读取最新已发布目录…'; $('status').classList.remove('error');
    try {
      if (opportunities) {
        const result = await readSaved('./japan-opportunities.json.gz', d => d && Array.isArray(d.items) && Array.isArray(d.stores) && d.meta);
        if (epoch !== loadEpoch) return;
        payload = result.data; directorySaved = result.fromSaved; manifest = null;
        activeProgress = {loaded: 1, total: 1, failed: [], complete: true, fromSaved: result.fromSaved};
        populateStores(); populateLanguages(); applyComparisonMode(); renderSources(); filter();
      } else {
        let result;
        try { result = await readSaved('./japan-market-manifest.json', d => d && Number(d.schemaVersion ?? d.meta?.schemaVersion) === 2 && Array.isArray(d.stores) && Array.isArray(d.shards) && d.meta); }
        catch (error) {
          // A previous published site may not yet have the shard manifest.
          result = await readSaved('./japan-market.json.gz', d => d && Array.isArray(d.items) && Array.isArray(d.stores) && d.meta);
        }
        if (epoch !== loadEpoch) return;
        directorySaved = result.fromSaved;
        manifest = Array.isArray(result.data.shards) ? result.data : null;
        payload = manifest ? {meta: manifest.meta, stores: manifest.stores, items: []} : result.data;
        if (manifest) {
          const urls = manifest.shards.map(s => s.url);
          loader.retain(urls);
          void JapanCache.pruneShards?.(urls);
        }
        populateStores(); renderSources(); updateStatus();
        await loadSelection();
      }
      $('fxNote').textContent = opportunities ? `汇率时间 ${time(payload.meta.fxSourceAt)}。仅比较同版本、同语言、同闪别的单卡；回收按 NM，NM～NM- 买入品相须验品。未填写的运费、税费等尚未扣除；最终库存与回收条件以店铺核验为准。` : '数量按原店报价统计，不等于独立卡牌数量。采集时间、版本核对与回收限额分别保留；刷新不会把历史报价变成新报价。';
    } catch (error) {
      if (epoch !== loadEpoch) return;
      $('status').textContent = '目录加载失败，请稍后点“刷新报价”重试。'; $('status').classList.add('error'); console.error(error);
    } finally {
      if (epoch === loadEpoch) {
        $('refresh').disabled = false;
        refreshAfterCloudBuild({detail: window.MtgCloudSync?.latest});
      }
    }
  }
  let lastCloudReload = '';
  function refreshAfterCloudBuild(event) {
    const ready = event.detail;
    if (!payload || !ready?.generatedAt || $('refresh').disabled
        || ready.generatedAt === payload.meta?.generatedAt || ready.generatedAt === lastCloudReload) return;
    lastCloudReload = ready.generatedAt;
    void load();
  }
  document.addEventListener('cloud-sync-ready', refreshAfterCloudBuild);
  function applyDisplayPreferences() {
    if ($('pageSize')) $('pageSize').value = String(display.pageSize);
    if ($('density')) $('density').value = display.density;
    document.body.dataset.density = display.density;
  }
  for (const id of ['pageSize', 'density']) $(id)?.addEventListener('change', () => {
    display = MarketCore.displayPreferences({pageSize: $('pageSize')?.value, density: $('density')?.value});
    try { localStorage.setItem(DISPLAY_KEY, JSON.stringify(display)); } catch {}
    applyDisplayPreferences(); page = 1; filter();
  });
  let debounce;
  $('search').addEventListener('input', () => { clearTimeout(debounce); debounce = setTimeout(() => { page = 1; filter(); }, 180); });
  for (const input of document.querySelectorAll('.workspace input:not(#search), .workspace select')) if (!['pageSize', 'density'].includes(input.id)) input.addEventListener('change', () => {
    page = 1;
    if (!opportunities && input.id === 'buyer') loadSelection(); else { filter(); if (input.id === 'buyer') renderSources(); }
  });
  for (const input of document.querySelectorAll('.cost-grid input, #minStock, #minPercent, #maxCost')) input.addEventListener('input', () => { page = 1; filter(); });
  document.addEventListener('click', event => {
    const comparison = event.target.closest('button[data-comparison]');
    if (comparison) selectComparison(comparison.dataset.comparison);
    const store = event.target.closest('[data-store]');
    if (store && !nearComparison()) { $('buyer').value = $('buyer').value === store.dataset.store ? '' : store.dataset.store; page = 1; opportunities ? (filter(), renderSources()) : loadSelection(); }
    const product = event.target.closest('[data-product]');
    if (product) { category = product.dataset.product; loadSelection(); }
    const tab = event.target.closest('[data-scope]');
    if (tab) { scope = tab.dataset.scope; document.querySelectorAll('[data-scope]').forEach(x => x.setAttribute('aria-pressed', String(x === tab))); page = 1; filter(); }
    const pager = event.target.closest('[data-page]');
    if (pager && !pager.disabled) { page += pager.dataset.page === 'next' ? 1 : -1; render(); $('resultCount').scrollIntoView({block: 'start', behavior: 'smooth'}); }
    const watch = event.target.closest('[data-watch]');
    if (watch) { const id = watch.dataset.watch; watched.has(id) ? watched.delete(id) : watched.add(id); try { localStorage.setItem('mtg-japan-market-watch', JSON.stringify([...watched])); } catch {} filter(); }
  });
  $('clearFilters').addEventListener('click', () => {
    document.querySelector('.workspace form').reset(); scope = 'all'; page = 1; applyDisplayPreferences();
    if (nearComparison()) { nearSort = 'near'; $('sort').value = nearSort; }
    document.querySelectorAll('[data-scope]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.scope === scope)));
    opportunities ? (applyComparisonMode(), filter(), renderSources()) : loadSelection();
  });
  $('refresh').addEventListener('click', load);
  $('export').addEventListener('click', () => {
    const quote = value => '"' + (typeof value === 'number' && Number.isFinite(value) ? String(value) : String(value ?? '').replace(/^\s*[=+@-]/, "'$&")).replace(/"/g, '""') + '"';
    const complete = opportunities || activeProgress.complete;
    const coverage = complete ? '所选范围已加载' : '部分结果：所选范围未加载完整';
    const rows = opportunities ? [['牌名', '系列', '编号', '语言', '闪别', '买入店铺', '售价JPY', '回收店铺', '回收价JPY', '已填费用后JPY', '状态', '售价时间', '回收时间', '售价库存', '回收上限', '每张费用CNY', '额外成本百分比', 'CK回收百分比', '汇率时间', '买入来源', '回收来源'], ...result.map(r => [r.name, r.set, r.collectorNumber, r.language, finishName(r), shopName(r.sale.store), r.sale.priceJpy, shopName(r.buy.store), r.buy.priceJpy, r.calculation.net.toFixed(2), [r.calculation.inStock ? '记录有货' : '', ...r.calculation.reasons].filter(Boolean).join(' / '), r.sale.capturedAt, r.buy.capturedAt, r.sale.quantity, r.buy.quantity, settings().feeCny, settings().taxPercent, settings().ckPayout, payload.meta.fxSourceAt, r.sale.url, r.buy.url])] : [['产品类型', '原店商品编号', '牌名或产品名', '系列', '编号', '语言', '闪别', '品相', '原店品相', '单位', '店铺', '回收价JPY', '回收限额', '版本核对', '采集时间', '来源', '导出覆盖'], ...result.flatMap(r => r.quotes.map(q => [MarketCore.productType(r) === 'sealed' ? '密封' : '单卡', q.sourceProductId || r.sourceProductId, r.name || r.nameJa || r.rawName, r.set || r.rawSet, r.collectorNumber, r.language, MarketCore.productType(r) === 'sealed' ? '' : finishName(q), MarketCore.productType(r) === 'sealed' ? '' : conditionName(q.condition), sourceConditionName(q), unitName(r, q), shopName(q.store), q.priceJpy, q.quantity, quoteReview(r, q), q.capturedAt, q.url, coverage]))];
    if (nearComparison()) {
      const netColumn = rows[0].indexOf('已填费用后JPY'), statusColumn = rows[0].indexOf('状态');
      rows[0].push('回收/CK售价（%）', '最低比例（%）');
      result.forEach((row, index) => {
        rows[index + 1][netColumn] = Number(row.calculation.net.toFixed(4));
        rows[index + 1][statusColumn] = routeStatus(row).join(' / ');
        rows[index + 1].push(Number((returnRatio(row) * 100).toFixed(4)), 95);
      });
    }
    if (opportunities) {
      rows[0].push('日本回收方式');
      result.forEach((r, index) => rows[index + 1].push(channelLabel(r.buy.store)));
    }
    const blob = new Blob(['\ufeff' + rows.map(r => r.map(quote).join(',')).join('\r\n')], {type: 'text/csv;charset=utf-8'}), url = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = url; a.download = nearComparison() ? 'CK-晴屋-95%-近价比较.csv' : opportunities ? '跨店差价.csv' : `日本店铺${category === 'sealed' ? '密封产品' : '单卡回收价'}${complete ? '' : '-部分结果'}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  applyDisplayPreferences();
  load();
})();
