/* Quote calculations and immutable, cancellable shard loading. */
(() => {
  function fresh(value, hours, now = Date.now()) {
    const then = /(?:Z|[+-]\d\d:\d\d)$/.test(value || '') ? Date.parse(value) : NaN;
    return Number.isFinite(then) && now >= then && now - then <= hours * 3600000;
  }
  function finishOf(row) {
    return row.finish || (row.foil == null ? 'unknown' : row.foil ? 'foil' : 'nonfoil');
  }
  function quoteFresh(q, hours, now = Date.now()) {
    return !q.failed && fresh(q.capturedAt, hours, now) && (!q.sourceDocumentDate ||
      (/^\d{4}-\d{2}-\d{2}$/.test(q.sourceDocumentDate) && fresh(q.sourceDocumentDate + 'T00:00:00+09:00', hours, now)));
  }
  function productType(row) { return row.productType || 'card'; }
  function eligibleOpportunity(row) {
    const sale = row.sale, buy = row.buy;
    return Boolean(sale && buy && productType(row) === 'card' && productType(sale) === 'card' && productType(buy) === 'card'
      && sale.condition === 'NM' && buy.condition === 'NM' && sale.verified && buy.verified
      && sale.store !== buy.store && sale.scryfallId && sale.scryfallId === buy.scryfallId
      && sale.language && sale.language === buy.language && finishOf(sale) === finishOf(buy)
      && ['nonfoil', 'foil'].includes(finishOf(sale)));
  }
  function calculate(row, settings, meta, now = Date.now()) {
    const cost = Number(row.sale.priceJpy);
    const receive = Number(row.buy.priceJpy) * (row.buy.store === 'ck' ? settings.ckPayout / 100 : 1);
    const fees = Number(settings.feeCny) / Number(meta.jpyCny) + cost * Number(settings.taxPercent) / 100;
    const net = receive - cost - fees;
    const reasons = [...(row.reasons || [])];
    for (const [title, q] of [['售价', row.sale], ['回收价', row.buy]]) {
      if (!quoteFresh(q, q.store === 'ck' ? 6 : 24, now) && !reasons.includes(title + '需重新核价')) reasons.push(title + '需重新核价');
    }
    if ((row.sale.store === 'ck' || row.buy.store === 'ck') && !fresh(meta.fxSourceAt, 72, now) && !reasons.includes('汇率需更新')) reasons.push('汇率需更新');
    return {cost, receive, fees, net, percent: net / (cost + fees) * 100, reasons, recent: reasons.length === 0};
  }
  const searchText = row => [row.name, row.rawName, row.nameJa, row.cn, row.set, row.rawSet, row.collectorNumber, row.scryfallId, row.sourceProductId].join(' ').normalize('NFKC').toLowerCase();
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
  const core = {fresh, quoteFresh, finishOf, productType, eligibleOpportunity, calculate, search, searchText, quoteId, mergeRows, selectShards, createShardLoader};
  if (typeof module !== 'undefined') module.exports = core;
  if (typeof window !== 'undefined') window.MarketCore = core;
})();
