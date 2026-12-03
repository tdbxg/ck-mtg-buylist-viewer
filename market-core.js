/* Pure quote calculations, shared by the two views and regression tests. */
(() => {
  function fresh(value, hours, now = Date.now()) {
    const then = /(?:Z|[+-]\d\d:\d\d)$/.test(value || '') ? Date.parse(value) : NaN;
    return Number.isFinite(then) && now >= then && now - then <= hours * 3600000;
  }
  function calculate(row, settings, meta, now = Date.now()) {
    const cost = Number(row.sale.priceJpy);
    const receive = Number(row.buy.priceJpy) * (row.buy.store === 'ck' ? settings.ckPayout / 100 : 1);
    const fees = Number(settings.feeCny) / Number(meta.jpyCny) + cost * Number(settings.taxPercent) / 100;
    const net = receive - cost - fees;
    const reasons = [...(row.reasons || [])];
    for (const [title, q] of [['售价',row.sale],['回收价',row.buy]]) {
      if (!fresh(q.capturedAt, q.store === 'ck' ? 6 : 24, now) && !reasons.includes(title+'需重新核价')) reasons.push(title+'需重新核价');
    }
    if ((row.sale.store === 'ck' || row.buy.store === 'ck') && !fresh(meta.fxSourceAt,72,now) && !reasons.includes('汇率需更新')) reasons.push('汇率需更新');
    return {cost, receive, fees, net, percent: net/(cost+fees)*100, reasons, recent: reasons.length === 0};
  }
  function search(row, query) {
    const text = [row.name,row.nameJa,row.cn,row.set,row.collectorNumber,row.scryfallId].join(' ').normalize('NFKC').toLowerCase();
    return query.normalize('NFKC').toLowerCase().trim().split(/\s+/).every(part=>text.includes(part));
  }
  const core = {fresh, calculate, search};
  if (typeof module !== 'undefined') module.exports = core;
  if (typeof window !== 'undefined') window.MarketCore = core;
})();
