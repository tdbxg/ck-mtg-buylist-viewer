/* Exact-source card image cache; other printings retain their original URL. */
(() => {
  const base = new URL('.', document.currentScript.src);
  let images = {};
  const waiting = new Set();
  function local(source) {
    const item = images[source];
    return item && /^card-images\/[0-9a-f-]{36}-[0-9a-f]{12}\.jpg$/.test(item.path)
      ? new URL(item.path, base).href : source;
  }
  function attach(img, source) {
    if (!source) return;
    img.dataset.imageSource = source;
    img.referrerPolicy = 'no-referrer';
    img.onerror = () => {
      if (img.src !== source) { img.src = source; return; }
      img.classList.add('image-unavailable');
      img.alt = `${img.alt || '卡图'}（加载失败，可点版本来源查看）`;
    };
    img.src = local(source);
    if (img.src === source) waiting.add(img);
  }
  const ready = fetch(new URL('card-images.json', base), {cache: 'no-cache'})
    .then(r => { if (!r.ok) throw new Error('Image cache unavailable'); return r.json(); })
    .then(data => {
      images = data.images || {};
      for (const img of waiting) {
        if (img.isConnected && local(img.dataset.imageSource) !== img.src) img.src = local(img.dataset.imageSource);
      }
      waiting.clear();
    }).catch(() => { waiting.clear(); });
  window.CardImages = { attach, url: local, ready };
})();
