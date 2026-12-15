/* Replace a published CK snapshot only after its generation is verified. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CkAutoRefresh = api;
})(typeof window === 'undefined' ? null : window, function () {
  'use strict';
  function instant(value) {
    if (typeof value !== 'string' || !/(?:Z|[+-]\d\d:\d\d)$/i.test(value)) return null;
    const result = Date.parse(value);
    return Number.isFinite(result) ? result : null;
  }
  function create({current, visible, busy, readVersion, load, apply, onError = () => {}}) {
    let pending = null;
    function check() {
      if (pending) return pending;
      if (!visible()) return Promise.resolve({status: 'hidden'});
      if (busy()) return Promise.resolve({status: 'busy'});
      const before = current();
      const beforeTime = instant(before?.data?.meta?.generatedAt);
      if (!before?.data || beforeTime === null) return Promise.resolve({status: 'unavailable'});
      pending = (async () => {
        try {
          const version = await readVersion();
          const nextTime = instant(version?.generatedAt);
          if (nextTime === null) return {status: 'invalid'};
          if (nextTime < beforeTime || (nextTime === beforeTime && !before.cached)) return {status: 'current'};
          const snapshot = await load(version, before.full);
          if (snapshot?.meta?.generatedAt !== version.generatedAt) return {status: 'mismatch'};
          const latest = current();
          if (!visible() || busy() || latest?.data !== before.data || latest?.full !== before.full) {
            return {status: 'changed'};
          }
          await apply(snapshot);
          return {status: 'updated', generatedAt: version.generatedAt};
        } catch (error) {
          onError(error);
          return {status: 'error'};
        } finally {
          pending = null;
        }
      })();
      return pending;
    }
    return {check};
  }
  return {create};
});
