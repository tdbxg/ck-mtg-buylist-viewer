/* Consume published physical-print proofs, never infer a match from card names. */
(() => {
  const finishes = {nonfoil:"不闪",foil:"普通闪",etched:"蚀刻闪",surgefoil:"突波闪",
    silverfoil:"银幕闪",galaxyfoil:"银河闪",ripplefoil:"波纹闪",halofoil:"光环闪",
    texturedfoil:"纹理闪",stepandcompleat:"完化闪",raisedfoil:"浮雕闪",
    confettifoil:"纸屑闪",gilded:"鎏金闪",neonink:"霓虹墨",poolpartyfoil:"泳池派对闪",
    gleaminggold:"闪耀黄金闪"};
  const positive = value => typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
  const round = value => Math.round(value * 100) / 100;
  const empty = status => ({priceJpy:null,priceCny:null,spreadCny:null,current:false,status,
    capturedAt:null,url:null,finishLabel:"",fxStatus:""});
  const fresh = (time, hours, now) => Number.isFinite(Date.parse(time))
    && now >= Date.parse(time) && now - Date.parse(time) <= hours * 3600000;

  function sourceUrl(row) {
    try {
      const url = new URL(row.hareruyaUrl);
      return url.origin === "https://www.hareruyamtg.com" && !url.username && !url.password
        && /^\d+$/.test(String(row.productId))
        && url.pathname === `/ja/purchase/detail/${row.productId}`
        && url.searchParams.get("lang") === "EN" ? url.href : null;
    } catch { return null; }
  }

  function buildIndex(catalog, meta) {
    if (!Array.isArray(catalog?.items) || !Number.isFinite(Date.parse(meta?.generatedAt))
        || catalog.meta?.generatedAt !== meta.generatedAt
        || catalog.items.length !== meta.screenedEnglish
        || meta.catalog?.path !== "hareruya_opportunity_catalog.json.gz") {
      throw new Error("晴屋报价与核验目录批次不一致");
    }
    const quotes = new Map();
    for (const row of catalog.items) {
      const proof = row.treatmentEvidence;
      const url = sourceUrl(row);
      if (row.matchStatus !== "verified" || row.language !== "EN" || row.condition !== "NM"
          || !row.ckSku || !row.scryfallId || !url || !proof
          || proof.ckSku !== row.ckSku || proof.scryfallId !== row.scryfallId
          || proof.treatment !== row.finish || !["nonfoil","foil","etched"].includes(proof.officialFinish)
          || proof.evidenceBasis !== "explicitBothSourcesAndOfficialPhysicalPrint") continue;
      const record = {sku:row.ckSku,sid:row.scryfallId,variation:proof.ckVariation || "",
        foil:proof.officialFinish !== "nonfoil",finish:row.finish,url,productId:row.productId,
        price:positive(row.hareruyaBuyJpy),capturedAt:row.hareruyaCapturedAt,
        status:row.quoteStatus,available:row.buyAvailable};
      const entries = quotes.get(row.ckSku) || new Map();
      entries.set(JSON.stringify(record), record);
      quotes.set(row.ckSku, entries);
    }
    return {quotes,generatedAt:meta.generatedAt,usdJpy:positive(meta.usdJpy),
      usdCny:positive(meta.usdCny),fxAt:meta.fxAt,
      quoteHours:positive(meta.maxAgeHours?.hareruya) || 24,
      fxHours:positive(meta.maxAgeHours?.fx) || 72};
  }

  function quote(index, row, {now=Date.now(),cached=false}={}) {
    const entries = index?.quotes.get(row.sku);
    if (!entries?.size) return empty("未匹配英文同版本");
    if (entries.size !== 1) return empty("多条报价冲突 · 待核对");
    const item = entries.values().next().value;
    if (item.sid !== row.scryfallId || item.foil !== Boolean(row.foil)
        || item.variation !== (row.variation || "")) return empty("版本或工艺待核对");
    const fx = index.usdJpy && index.usdCny ? index.usdCny / index.usdJpy : null;
    const fxFresh = fx && fresh(index.fxAt, index.fxHours, now);
    const quoteFresh = item.available === true && item.status === "current"
      && fresh(item.capturedAt, index.quoteHours, now);
    const status = cached ? "缓存历史报价" : !item.available ? "历史报价 · 停收或未刊价"
      : !quoteFresh ? "历史报价 · 待更新" : "已核对英文同版本";
    const retail = positive(row.retailUsd) || positive(row.conditions?.nm_price);
    return {priceJpy:item.price,priceCny:item.price && fx ? round(item.price * fx) : null,
      spreadCny:item.price && fx && retail ? round((item.price / index.usdJpy - retail) * index.usdCny) : null,
      current:Boolean(item.price && quoteFresh && fxFresh && !cached),
      status:item.price ? status : "晴屋未刊有效报价",capturedAt:item.capturedAt,
      url:item.url,finishLabel:finishes[item.finish] || item.finish,
      fxStatus:!fx ? "汇率未注明" : !fxFresh ? "汇率待更新" : "",
      fxAt:index.fxAt};
  }

  function date(time) {
    if (!Number.isFinite(Date.parse(time))) return "未注明";
    return new Intl.DateTimeFormat("zh-CN", {timeZone:"Asia/Shanghai",year:"numeric",
      month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",
      hourCycle:"h23"}).format(new Date(time));
  }

  const escape = text => String(text ?? "").replace(/[&<>"']/g,
    c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const api = {buildIndex,quote,date,escape};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.CkHareruya = api;
})();
