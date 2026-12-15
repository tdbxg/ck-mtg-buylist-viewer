/* One last-good parsed snapshot per URL; original quote times are never changed. */
(() => {
  const DB_NAME = "mtg-japan-quotes-v1";
  let opening;
  function openDB() {
    if (!opening) opening = new Promise((resolve) => {
      try {
        const request = indexedDB.open(DB_NAME, 1);
        request.onupgradeneeded = () => request.result.createObjectStore("snapshots");
        request.onsuccess = () => resolve(request.result);
        request.onerror = request.onblocked = () => resolve(null);
      } catch { resolve(null); }
    });
    return opening;
  }
  function key(url) {
    const parsed = new URL(url, location.href);
    if (parsed.origin !== location.origin) throw new Error("只缓存本站公开数据");
    return parsed.origin + parsed.pathname;
  }
  async function record(url, value) {
    const db = await openDB();
    if (!db) return null;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction("snapshots", value ? "readwrite" : "readonly");
        const store = tx.objectStore("snapshots");
        const request = value ? store.put(value, key(url)) : store.get(key(url));
        tx.oncomplete = () => resolve(value || request.result || null);
        tx.onerror = tx.onabort = () => resolve(null);
      } catch { resolve(null); }
    });
  }
  // Restrict cleanup to this site's immutable Japan shards, never other feeds.
  function shardKey(url) {
    if (typeof url !== "string") return null;
    try {
      const parsed = new URL(url, location.href);
      const base = new URL("./japan-data/", location.href);
      if (parsed.origin !== location.origin || !parsed.pathname.startsWith(base.pathname)) return null;
      const name = parsed.pathname.slice(base.pathname.length);
      if (!/^[a-z0-9_-]+-(?:card|sealed)-[a-f0-9]{16}\.json\.gz$/.test(name)) return null;
      return parsed.origin + parsed.pathname;
    } catch { return null; }
  }
  async function pruneShards(currentURLs) {
    try {
      if (!Array.isArray(currentURLs)) return;
      const keys = currentURLs.map(shardKey);
      // A malformed manifest cannot authorize eviction of any saved data.
      if (keys.some(value => !value)) return;
      const current = [...new Set(keys)].sort();
      const db = await openDB();
      if (!db) return;
      const historyKey = new URL("./japan-data/", location.href).href + "@cache-manifests-v1";
      await new Promise(resolve => {
        try {
          const tx = db.transaction("snapshots", "readwrite");
          const store = tx.objectStore("snapshots");
          tx.oncomplete = tx.onerror = tx.onabort = () => resolve();
          const history = store.get(historyKey);
          history.onsuccess = () => {
            try {
              const saved = history.result || {};
              const prior = Array.isArray(saved.current) ? saved.current.filter(value => shardKey(value) === value).sort() : [];
              const unchanged = current.length === prior.length && current.every((value, i) => value === prior[i]);
              const previous = unchanged && Array.isArray(saved.previous) ? saved.previous.filter(value => shardKey(value) === value) : prior;
              const keep = new Set([...current, ...previous]);
              // Key cursors avoid deserializing the large cached quote objects.
              const request = store.openKeyCursor();
              request.onsuccess = () => {
                try {
                  const cursor = request.result;
                  if (!cursor) { store.put({current, previous}, historyKey); return; }
                  if (shardKey(cursor.key) === cursor.key && !keep.has(cursor.key)) store.delete(cursor.key);
                  cursor.continue();
                } catch { try { tx.abort(); } catch {} resolve(); }
              };
            } catch { try { tx.abort(); } catch {} resolve(); }
          };
        } catch { resolve(); }
      });
    } catch { /* Cache maintenance must not interrupt quote loading. */ }
  }
  let pakoLoading;
  async function decode(response, url) {
    if (!new URL(url, location.href).pathname.endsWith(".gz")) return response.json();
    if ("DecompressionStream" in window && response.body) {
      try { return await new Response(response.clone().body.pipeThrough(new DecompressionStream("gzip"))).json(); }
      catch { /* Some hosts decompress the body themselves. */ }
    }
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return JSON.parse(new TextDecoder().decode(bytes));
    if (!window.pako?.inflate) {
      if (!pakoLoading) pakoLoading = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "./pako_inflate.min.js?v=20260706-pako";
        script.onload = resolve;
        script.onerror = () => { pakoLoading = null; reject(new Error("解压组件加载失败")); };
        document.head.appendChild(script);
      });
      await pakoLoading;
    }
    return JSON.parse(window.pako.inflate(bytes, { to: "string" }));
  }
  const valid = (data) => data && typeof data === "object" && !Array.isArray(data);
  async function read(url) { return (await record(url))?.data || null; }
  async function load(url, validate = valid, options = {}) {
    key(url);
    const previous = await record(url);
    // Revalidate a stable URL: unchanged data uses the browser's HTTP cache.
    const fetchOptions = { cache: "no-cache" };
    if (options.signal) fetchOptions.signal = options.signal;
    const response = await fetch(url, fetchOptions);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const etag = response.headers.get("ETag");
    if (etag && previous?.etag === etag && validate(previous.data)) {
      if (response.body) await response.body.cancel();
      if (options.signal?.aborted) throw new Error("价格数据请求已取消");
      return previous.data;
    }
    const data = await decode(response, url);
    if (!validate(data)) throw new Error("价格数据格式不正确，保留已保存结果");
    if (options.signal?.aborted) throw new Error("价格数据请求已取消");
    await record(url, { data, etag });
    return data;
  }
  window.JapanCache = { read, load, pruneShards };
})();
