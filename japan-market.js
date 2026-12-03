(() => {
  const mode = document.body.dataset.mode;
  const opportunities = mode === 'opportunities';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const link = value => /^https?:\/\//.test(value || '') ? esc(value) : '#';
  const fmt = (n, digits=0) => Number(n).toLocaleString('zh-CN',{maximumFractionDigits:digits});
  const yen = n => `¥${fmt(n)}`;
  const time = value => value ? new Date(value).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}) : '时间未提供';
  let payload, result=[], page=1, scope=opportunities?'live':'all', cached=false;
  let watched;
  try { watched = new Set(JSON.parse(localStorage.getItem('mtg-japan-market-watch') || '[]')); } catch { watched = new Set(); }
  const names = {ck:'Card Kingdom',hareruya:'晴屋',cardrush:'Card Rush',bigmagic:'BIGMAGIC 秋叶原',toretoku:'トレトク',dorasuta:'龙星 Dragon Star'};
  const PAGE = 30;
  const settings = () => ({feeCny:Math.max(0,Number($('feeCny')?.value || 0)),taxPercent:Math.max(0,Number($('taxPercent')?.value || 0)),ckPayout:Math.max(0,Math.min(100,Number($('ckPayout')?.value || 100)))});
  const stock = n => n == null ? '库存待确认' : n > 0 ? `有货 ${fmt(n)} 张` : '当前缺货';
  const finish = row => row.foil == null ? '闪别待核对' : row.foil ? '闪卡' : '非闪';
  function identity(row) {
    return `<div class="identity"><img class="card-art" loading="lazy" data-card-src="${esc(row.image||'')}" alt="${esc(row.name||row.nameJa)}"><div class="identity-text"><h2>${esc(row.cn || row.name || row.nameJa || '待核对牌名')}</h2><p class="cn">${esc(row.cn ? row.name : row.nameJa || '')}</p><div class="tags"><span class="tag">${esc((row.set||'?').toUpperCase())} #${esc(row.collectorNumber||'?')}</span><span class="tag">${row.language==='EN'?'英文':row.language==='JP'?'日文':'语言待核'}</span><span class="tag">${finish(row)}</span></div></div></div>`;
  }
  function watchButton(id) {
    return `<button class="watch" data-watch="${esc(id)}" aria-pressed="${watched.has(id)}" aria-label="关注此记录">${watched.has(id)?'★ 已关注':'☆ 关注'}</button>`;
  }
  function buyCard(row) {
    const selected = $('buyer').value;
    const quotes = row.quotes.filter(q=>!selected || q.store===selected).sort((a,b)=>b.priceJpy-a.priceJpy);
    const best = Math.max(...quotes.map(q=>q.priceJpy));
    return `<article class="quote-card">${identity(row)}<ul class="quote-list">${quotes.map(q=>`<li><div><span class="shop-name">${esc(names[q.store])}</span><small>${MarketCore.fresh(q.capturedAt,24)?'近期采集':'历史报价'} · ${time(q.capturedAt)}</small>${!q.verified?'<span class="tag warn">版本 / 闪别待核对</span>':''}</div><div><div class="price ${q.priceJpy===best?'best':''}">${yen(q.priceJpy)}</div><a href="${link(q.url)}" target="_blank" rel="noreferrer">店铺回收清单 ↗</a></div></li>`).join('')}</ul><div class="card-footer"><small class="note">${quotes.some(q=>!q.verified)?'含待核对报价 · 请核对原店版本':quotes.length>1?'同版本 · 同语言对照':'公开回收参考价'}</small>${watchButton(row.key)}</div></article>`;
  }
  function routeCard(row) {
    const c = row.calculation;
    const original = q => q.currency==='USD' ? `$${fmt(q.originalPrice,2)} ≈ ${yen(q.priceJpy)}` : yen(q.priceJpy);
    return `<article class="route">${identity(row)}<div class="step"><span class="step-label">买入 · NM 售价</span><span class="shop-name">${esc(names[row.sale.store])}</span><div class="amount">${original(row.sale)}</div><small>${stock(row.sale.quantity)} · ${time(row.sale.capturedAt)}</small><a href="${link(row.sale.url)}" target="_blank" rel="noreferrer">查看商品 ↗</a></div><span class="route-arrow" aria-hidden="true">→</span><div class="step"><span class="step-label">卖出 · 现金回收</span><span class="shop-name">${esc(names[row.buy.store])}</span><div class="amount">${original(row.buy)}</div><small>${row.buy.quantity==null?'回收限额未提供':`回收上限 ${fmt(row.buy.quantity)} 张`} · ${time(row.buy.capturedAt)}</small><a href="${link(row.buy.url)}" target="_blank" rel="noreferrer">核对回收价 ↗</a></div><div class="spread"><div><span class="step-label">扣已填费用后</span><div class="amount">+${yen(c.net)}</div><span class="percent">${fmt(c.percent,1)}% · 约 ¥${fmt(c.net*payload.meta.jpyCny,2)} 人民币</span></div><div class="route-status ${c.recent?'good':''}">${c.recent?'有货 · 近期报价':esc(c.reasons.join(' / '))}${row.buy.store==='ck'?` · CK 按 ${settings().ckPayout}% 估算`:''}</div>${watchButton(row.id)}</div></article>`;
  }
  function renderSources() {
    $('sources').innerHTML = payload.stores.map(s=>`<button class="source-card" data-store="${esc(s.id)}" aria-pressed="${$('buyer').value===s.id}" ${!s.displayQuotes?'disabled':''}><span class="shop"><i class="dot ${s.status==='unavailable'?'off':s.status==='partial'||s.status==='retained'?'warn':''}"></i>${esc(s.name)}</span><strong>${s.displayQuotes?fmt(s.displayQuotes):'待接入'}</strong><small>${s.status==='unavailable'?'公开接口暂不可读':s.status==='retained'?'本次更新失败 · 保留上次数据':'条回收报价 · '+time(s.capturedAt)}</small></button>`).join('');
    $('sourceDetails').innerHTML = payload.stores.map(s=>`<p class="source-detail"><a href="${link(s.url)}" target="_blank" rel="noreferrer">${esc(s.name)} ↗</a>：${esc(s.coverage)}。${fmt(s.verifiedQuotes||0)} 条版本已核对${s.sourceUpdatedAt===null?'；店铺未提供更新时间，显示的是采集时间':''}。</p>`).join('');
  }
  function filter() {
    if (!payload) return;
    const query=$('search').value, buyer=$('buyer').value, sort=$('sort').value;
    let rows=payload.items.filter(r=>MarketCore.search(r,query));
    const finishFilter=$('finish').value;
    if(finishFilter) rows=rows.filter(r=>finishFilter==='unknown'?r.foil==null:finishFilter==='foil'?r.foil===true:r.foil===false);
    if (opportunities) {
      rows=rows.filter(r=>(!buyer||r.buy.store===buyer)&&(!$('seller').value||r.sale.store===$('seller').value));
      rows=rows.map(r=>({...r,calculation:MarketCore.calculate(r,settings(),payload.meta)})).filter(r=>r.calculation.net>Math.max(0,Number($('minimum').value||0)));
      const live=rows.filter(r=>r.calculation.recent).length;
      $('scopeAll').textContent=fmt(rows.length);$('scopeLive').textContent=fmt(live);$('scopeReview').textContent=fmt(rows.length-live);
      rows=rows.filter(r=>scope==='all'||(scope==='live'?r.calculation.recent:!r.calculation.recent));
      rows.sort((a,b)=>sort==='percent'?b.calculation.percent-a.calculation.percent:sort==='cost'?a.calculation.cost-b.calculation.cost:b.calculation.net-a.calculation.net);
    } else {
      rows=rows.filter(r=>(!$('language').value||r.language===$('language').value)&&r.quotes.some(q=>!buyer||q.store===buyer));
      if ($('multiple').checked) rows=rows.filter(r=>new Set(r.quotes.map(q=>q.store)).size>1);
      if ($('verified').checked) rows=rows.filter(r=>r.quotes.some(q=>(!buyer||q.store===buyer)&&q.verified));
      if ($('recent').checked) rows=rows.filter(r=>r.quotes.some(q=>(!buyer||q.store===buyer)&&MarketCore.fresh(q.capturedAt,24)));
      const max=r=>Math.max(...r.quotes.filter(q=>!buyer||q.store===buyer).map(q=>q.priceJpy));
      rows.sort((a,b)=>sort==='name'?String(a.name).localeCompare(String(b.name)):sort==='buyAsc'?max(a)-max(b):max(b)-max(a));
    }
    if ($('watched').checked) rows=rows.filter(r=>watched.has(r.id||r.key));
    result=rows;page=Math.min(page,Math.max(1,Math.ceil(rows.length/PAGE)));render();renderSources();
  }
  function render() {
    $('resultCount').textContent=fmt(result.length);
    $('results').innerHTML=result.slice((page-1)*PAGE,page*PAGE).map(opportunities?routeCard:buyCard).join('');
    $('empty').hidden=result.length>0;
    for (const img of $('results').querySelectorAll('[data-card-src]')) {
      if (img.dataset.cardSrc) CardImages.attach(img,img.dataset.cardSrc); else img.hidden=true;
    }
    for(const el of document.querySelectorAll('[data-page-label]')) el.textContent=`${page} / ${Math.max(1,Math.ceil(result.length/PAGE))}`;
    for(const el of document.querySelectorAll('[data-page]')) el.disabled=el.dataset.page==='prev'?page===1:page*PAGE>=result.length;
  }
  async function load() {
    $('refresh').disabled=true;$('status').textContent='正在读取最新已发布报价…';$('status').classList.remove('error');
    const url=opportunities?'./japan-opportunities.json.gz':'./japan-market.json.gz';
    try {
      try {payload=await JapanCache.load(url,d=>Array.isArray(d.items)&&Array.isArray(d.stores)&&d.meta);cached=false;}
      catch(error){const saved=await JapanCache.read(url);if(!saved)throw error;payload=saved;cached=true;}
      if (!$('buyer').options.length||$('buyer').options.length===1) {
        $('buyer').innerHTML='<option value="">全部回收店铺</option>'+payload.stores.filter(s=>s.displayQuotes>0).map(s=>`<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('')+(opportunities?'<option value="ck">Card Kingdom</option>':'');
      }
      $('status').textContent=`${cached?'更新失败，正在显示已保存数据 · ':''}汇总生成 ${time(payload.meta.generatedAt)} · ${payload.stores.filter(s=>s.displayQuotes>0).length} 家日本店铺已接入${opportunities?` · 1 USD ≈ ${fmt(payload.meta.usdJpy,2)} JPY`:''}`;
      $('status').classList.toggle('error',cached);
      $('fxNote').textContent=opportunities?`汇率时间 ${time(payload.meta.fxSourceAt)}。当前销售来源：CK、晴屋；其他店铺暂接入回收价。未填写的运费、税费等尚未扣除；库存与最终回收价以店铺核验为准。`:'每家店铺的覆盖范围和采集时间单独标注。历史报价不会因刷新页面变成新报价。';
      filter();
    } catch(error){$('status').textContent='数据加载失败，请稍后点“刷新报价”重试。';$('status').classList.add('error');console.error(error);}
    finally{$('refresh').disabled=false;}
  }
  for(const input of document.querySelectorAll('.cost-grid input')) input.addEventListener('input',()=>{page=1;filter();});
  let debounce;
  $('search').addEventListener('input',()=>{clearTimeout(debounce);debounce=setTimeout(()=>{page=1;filter();},180);});
  for(const input of document.querySelectorAll('.workspace input:not(#search),.workspace select')) input.addEventListener('change',()=>{page=1;filter();});
  document.addEventListener('click',event=>{
    const store=event.target.closest('[data-store]');if(store){$('buyer').value=$('buyer').value===store.dataset.store?'':store.dataset.store;page=1;filter();}
    const tab=event.target.closest('[data-scope]');if(tab){scope=tab.dataset.scope;document.querySelectorAll('[data-scope]').forEach(x=>x.setAttribute('aria-pressed',String(x===tab)));page=1;filter();}
    const pager=event.target.closest('[data-page]');if(pager&&!pager.disabled){page+=pager.dataset.page==='next'?1:-1;render();$('resultCount').scrollIntoView({block:'start',behavior:'smooth'});}
    const watch=event.target.closest('[data-watch]');if(watch){let id=watch.dataset.watch;watched.has(id)?watched.delete(id):watched.add(id);try{localStorage.setItem('mtg-japan-market-watch',JSON.stringify([...watched]));}catch{}filter();}
  });
  $('clearFilters').addEventListener('click',()=>{document.querySelector('.workspace form').reset();scope=opportunities?'live':'all';page=1;document.querySelectorAll('[data-scope]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.scope===scope)));filter();});
  $('refresh').addEventListener('click',load);
  $('export').addEventListener('click',()=>{
    const quote=v=>'"'+String(v??'').replace(/^[=+@-]/,"'$&").replace(/"/g,'""')+'"';
    const rows=opportunities?[['牌名','系列','编号','语言','闪别','买入店铺','售价JPY','回收店铺','回收价JPY','已填费用后JPY','状态','售价时间','回收时间','售价库存','回收上限','每张费用CNY','额外成本百分比','CK回收百分比','汇率时间','买入来源','回收来源'],...result.map(r=>[r.name,r.set,r.collectorNumber,r.language,finish(r),names[r.sale.store],r.sale.priceJpy,names[r.buy.store],r.buy.priceJpy,r.calculation.net.toFixed(2),r.calculation.reasons.join(' / ')||'有货近期',r.sale.capturedAt,r.buy.capturedAt,r.sale.quantity,r.buy.quantity,settings().feeCny,settings().taxPercent,settings().ckPayout,payload.meta.fxSourceAt,r.sale.url,r.buy.url])]:[['牌名','系列','编号','语言','闪别','店铺','回收价JPY','版本核对','采集时间','来源'],...result.flatMap(r=>r.quotes.filter(q=>!$('buyer').value||q.store===$('buyer').value).map(q=>[r.name,r.set,r.collectorNumber,r.language,finish(r),names[q.store],q.priceJpy,q.verified?'已核对':'待核对',q.capturedAt,q.url]))];
    const blob=new Blob(['\ufeff'+rows.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=opportunities?'跨店差价.csv':'日本店铺回收价.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  load();
})();
