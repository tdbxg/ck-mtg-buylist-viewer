/* Quote calculations and immutable, cancellable shard loading. */
(() => {
  function fresh(value, hours, now = Date.now()) {
    const then = /(?:Z|[+-]\d\d:\d\d)$/.test(value || '') ? Date.parse(value) : NaN;
    return Number.isFinite(then) && now >= then && now - then <= hours * 3600000;
  }
  function finishOf(row) {
    return row.finish || (row.foil == null ? 'unknown' : row.foil ? 'foil' : 'nonfoil');
  }
  const SUPPORTED_FINISHES = ['nonfoil', 'foil', 'etched', 'halofoil', 'surgefoil', 'galaxyfoil', 'confettifoil', 'raisedfoil', 'texturedfoil', 'neonink', 'gilded', 'stepandcompleat', 'poolpartyfoil', 'gleaminggold', 'ripplefoil', 'silverfoil', 'firstplacefoil', 'fracturefoil', 'manafoil', 'chocobotrackfoil', 'oilslick', 'emblemfoil', 'facetfoil', 'dragonscalefoil', 'cosmicfoil', 'singularityfoil', 'doublerainbowfoil', 'outofsightfoil'];
  function matchesFinish(row, selected) {
    const finish = finishOf(row);
    return !selected || (selected === 'special'
      ? !['nonfoil', 'foil', 'etched', 'unknown', 'not_applicable'].includes(finish)
      : finish === selected);
  }
  function quoteFresh(q, hours, now = Date.now()) {
    return !q.failed && fresh(q.capturedAt, hours, now) && (!q.sourceDocumentDate ||
      (/^\d{4}-\d{2}-\d{2}$/.test(q.sourceDocumentDate) && fresh(q.sourceDocumentDate + 'T00:00:00+09:00', hours, now)));
  }
  function productType(row) { return row.productType || 'card'; }
  function languageCode(value) {
    const code = String(value ?? '').trim().replace(/_/g, '-').toUpperCase();
    if (!code || code === 'UNKNOWN' || code === 'UND') return 'unknown';
    return {JA: 'JP', 'ZH-HANS': 'ZH-CN', 'ZH-HANT': 'ZH-TW', ZHS: 'ZH-CN', ZHT: 'ZH-TW', OTHER: 'other'}[code] || code;
  }
  function saleQuantity(row) {
    // Buy-side quantity is a buylist quota, never retail stock. Missing,
    // malformed and negative source values must remain unknown, not zero.
    const value = row.sale?.quantity;
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
  }
  function stockState(row) {
    const quantity = saleQuantity(row);
    if (quantity != null) return quantity > 0 ? 'in_stock' : 'out_of_stock';
    const sale = row.sale || {};
    return sale.quantity == null && sale.stockEvidence && ['in_stock', 'out_of_stock'].includes(sale.stockStatus) ? sale.stockStatus : 'unknown';
  }
  const JAPAN_STORES = ['hareruya', 'cardrush', 'bigmagic', 'bigweb_online', 'toretoku', 'dorasuta', 'dorasuta_otaroad_mtg'];
  function matchesStock(row, selected = 'all', minimum = 0, japaneseStores = JAPAN_STORES) {
    const quantity = saleQuantity(row), state = stockState(row);
    const threshold = Math.max(0, Math.floor(Number(minimum) || 0));
    if (threshold > 0 && (quantity == null || quantity < threshold)) return false;
    if (selected === 'in_stock') return state === 'in_stock';
    if (selected === 'ck_in_stock') return state === 'in_stock' && row.sale?.store === 'ck';
    if (selected === 'japan_in_stock') return state === 'in_stock' && typeof row.sale?.store === 'string' && Boolean(row.sale.store) && row.sale.store !== 'ck'
      && japaneseStores.some(store => (typeof store === 'string' ? store : store?.id) === row.sale.store);
    if (selected === 'out_of_stock' || selected === 'unknown') return state === selected;
    return selected === 'all' || !selected;
  }
  function matchesOpportunityFilters(row, filters = {}, japaneseStores = JAPAN_STORES) {
    if (!matchesStock(row, filters.stockFilter || 'all', filters.minStock, japaneseStores)) return false;
    if (filters.language && languageCode(row.sale?.language ?? row.language) !== languageCode(filters.language)) return false;
    const minimum = Math.max(0, Number(filters.minPercent) || 0);
    if (!Number.isFinite(row.calculation?.percent) || (!filters.ignoreMinimumPercent && row.calculation.percent < minimum)) return false;
    const maximum = filters.maxCost == null || filters.maxCost === '' ? null : Number(filters.maxCost);
    return maximum == null || (Number.isFinite(maximum) && row.calculation.cost <= maximum);
  }
  function displayPreferences(value = {}) {
    const size = Number(value?.pageSize);
    return {pageSize: [60, 120, 240].includes(size) ? size : 60,
      density: value?.density === 'comfortable' ? 'comfortable' : 'compact'};
  }
  function eligibleOpportunity(row) {
    const sale = row.sale, buy = row.buy;
    return Boolean(sale && buy && productType(row) === 'card' && productType(sale) === 'card' && productType(buy) === 'card'
      && (sale.condition === 'NM' || (sale.condition === 'NM_RANGE' && sale.store === 'cardrush' && sale.retailSource && sale.conditionRaw === 'NM～NM-')) && buy.condition === 'NM' && sale.verified && buy.verified
      && sale.store !== buy.store && sale.scryfallId && sale.scryfallId === buy.scryfallId
      && sale.language && sale.language === buy.language && finishOf(sale) === finishOf(buy)
      && SUPPORTED_FINISHES.includes(finishOf(sale))
      && (['nonfoil', 'foil'].includes(finishOf(sale)) || [sale, buy].every(q =>
        q.treatmentEvidence?.treatment === finishOf(q) && q.treatmentEvidence?.scryfallId === q.scryfallId)));
  }
  function quoteUnits(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null;
    const fixed = value.toFixed(4);
    if (Number(fixed) !== value || !/^\d+\.\d{4}$/.test(fixed)) return null;
    return BigInt(fixed.replace('.', ''));
  }
  function eligibleCkHareruyaComparison(row) {
    if (!eligibleOpportunity(row) || row.sale.store !== 'ck' || row.buy.store !== 'hareruya'
        || row.sale.condition !== 'NM' || languageCode(row.sale.language) !== 'EN'
        || row.buy.quantity === 0 || [row.sale, row.buy].some(q =>
          q.quoteConflict || q.opportunityExcludedReason === 'conflictingQuotes')) return false;
    const cost = quoteUnits(row.sale.priceJpy), receive = quoteUnits(row.buy.priceJpy);
    // Published JPY quotes have at most four decimals; compare 95% inclusively
    // without rounding a just-below-threshold quote into the allowed range.
    return cost != null && receive != null && receive * 100n >= cost * 95n;
  }
  function calculate(row, settings, meta, now = Date.now()) {
    const cost = Number(row.sale.priceJpy);
    const receive = Number(row.buy.priceJpy) * (row.buy.store === 'ck' ? settings.ckPayout / 100 : 1);
    const fees = Number(settings.feeCny) / Number(meta.jpyCny) + cost * Number(settings.taxPercent) / 100;
    const net = receive - cost - fees;
    // Older published payloads carry age-only review messages. Quote age does
    // not change recorded prices or stock; actual update failures remain visible.
    const reasons = (row.reasons || []).filter(reason => !['售价需重新核价', '回收价需重新核价'].includes(reason));
    const stock = stockState(row);
    const stockReason = stock === 'unknown' ? '库存待确认' : stock === 'out_of_stock' ? '当前缺货' : '';
    if (stockReason && !reasons.includes(stockReason)) reasons.push(stockReason);
    for (const reason of [row.sale.condition === 'NM_RANGE' ? '销售品相为 NM～NM-，回收需验品' : '', row.sale.retailSource && row.sale.taxIncluded !== true ? '售价税费需核对' : '']) {
      if (reason && !reasons.includes(reason)) reasons.push(reason);
    }
    for (const [title, q] of [['售价', row.sale], ['回收价', row.buy]]) {
      const warning = title + '更新异常，保留原报价';
      if (q.failed && !reasons.includes(warning)) reasons.push(warning);
    }
    if ((row.sale.store === 'ck' || row.buy.store === 'ck') && !fresh(meta.fxSourceAt, 72, now) && !reasons.includes('汇率需更新')) reasons.push('汇率需更新');
    return {cost, receive, fees, net, percent: net / (cost + fees) * 100, reasons, inStock: stock === 'in_stock'};
  }
  const searchText = row => [row.name, row.rawName, row.nameJa, row.cn, row.set, row.rawSet, row.collectorNumber, row.scryfallId, row.sourceProductId, row.variant].join(' ').normalize('NFKC').toLowerCase();
  function search(row, query) {
    const text = searchText(row);
    return query.normalize('NFKC').toLowerCase().trim().split(/\s+/).every(part => text.includes(part));
  }
  function quoteId(q) {
    return q.id || JSON.stringify([q.store, q.sourceProductId, q.language, q.condition, q.finish, q.url, q.priceJpy, q.capturedAt]);
  }
  function mergeRows(groups) {
    const rows = new Map();
    for (const group of groups) for (const row of group) {
      if (!row.key || !Array.isArray(row.quotes)) throw new Error('报价分片缺少稳定编号');
      let current = rows.get(row.key);
      if (!current) {
        current = {...row, quotes: [], _quoteIds: new Set()};
        rows.set(row.key, current);
      }
      for (const quote of row.quotes) {
        const id = quoteId(quote);
        if (!current._quoteIds.has(id)) { current._quoteIds.add(id); current.quotes.push(quote); }
      }
    }
    return [...rows.values()].map(({_quoteIds, ...row}) => row);
  }
  function selectShards(manifest, type, store = '') {
    const result = manifest.shards.filter(s => s.productType === type && (!store || s.store === store));
    for (const shard of result) {
      if (!/^(?:\.\/)?japan-data\/[a-z0-9_-]+-(?:card|sealed)-[a-f0-9]{16}\.json\.gz$/.test(shard.url || '')) throw new Error('报价分片路径不正确');
    }
    return result;
  }
  function createShardLoader(readShard) {
    let version = 0;
    const cache = new Map(), pending = new Map();
    async function read(shard) {
      if (cache.has(shard.url)) return cache.get(shard.url);
      if (!pending.has(shard.url)) {
        pending.set(shard.url, Promise.resolve().then(() => readShard(shard)).then(data => {
          if (!data || !Array.isArray(data.items)) throw new Error('报价分片格式不正确');
          cache.set(shard.url, data); return data;
        }).finally(() => pending.delete(shard.url)));
      }
      return pending.get(shard.url);
    }
    return {
      cancel() { version += 1; },
      retain(urls) { const keep = new Set(urls); for (const key of cache.keys()) if (!keep.has(key)) cache.delete(key); },
      async load(shards, update) {
        const mine = ++version, groups = [], failed = [];
        let loaded = 0, fromSaved = false;
        const emit = () => update({items: mergeRows(groups), loaded, total: shards.length, failed: [...failed], fromSaved, complete: loaded === shards.length});
        emit();
        for (const shard of shards) {
          if (mine !== version) return;
          try {
            const data = await read(shard);
            if (mine !== version) return;
            groups.push(data.items); loaded += 1; fromSaved ||= Boolean(data.fromSaved);
          } catch (error) {
            if (mine !== version) return;
            failed.push(shard.url);
          }
          emit();
        }
      },
    };
  }
  const core = {fresh, quoteFresh, finishOf, matchesFinish, SUPPORTED_FINISHES, productType, languageCode, saleQuantity, stockState, matchesStock, matchesOpportunityFilters, displayPreferences, eligibleOpportunity, eligibleCkHareruyaComparison, calculate, search, searchText, quoteId, mergeRows, selectShards, createShardLoader};
  if (typeof module !== 'undefined') module.exports = core;
  if (typeof window !== 'undefined') window.MarketCore = core;
})();
