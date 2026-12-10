(function (root) {
  'use strict';
  function describe(release, mode = 'buylist') {
    if (release?.status !== 'SYNCED') return null;
    const value = release.japanDataset?.refresh;
    if (!value || !['ready', 'pending', 'failed'].includes(value.state)) return null;
    const comparison = mode === 'opportunities' ? release.japanDataset.opportunities : null;
    const ckCurrent = comparison?.ckObservedAt && comparison.ckObservedAt === value.targetCkGeneratedAt;
    return {state: value.state, generatedAt: comparison?.generatedAt || release.japanDataset.generatedAt,
      message: value.state === 'pending' ? (ckCurrent
        ? '已按最新 CK 价格更新差价；日本店铺新批次仍在后台更新。'
        : 'CK 页面已更新；差价正在后台重算，当前显示上次完整结果。')
        : value.state === 'failed' ? (ckCurrent
          ? '已按最新 CK 价格更新差价；日本店铺新批次暂未完成，保留已发布报价。'
          : 'CK 页面已更新；差价重算暂未完成，当前保留上次完整结果。') : ''};
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {describe};
  if (!root.document) return;
  const state = root.MtgCloudSync = {latest: null};
  let lastReady = '', polling = false, disabled = false;
  const banner = document.createElement('p');
  banner.id = 'cloudSyncStatus'; banner.setAttribute('role', 'status'); banner.hidden = true;
  banner.className = document.getElementById('status')?.className || 'status';
  document.getElementById('status')?.after(banner);
  async function check() {
    if (polling || disabled || document.hidden) return;
    polling = true;
    try {
      const response = await fetch('./cloud-sync-status.json', {cache: 'no-store', signal: AbortSignal.timeout(8000)});
      if (response.status === 404) { disabled = true; return; }
      if (!response.ok) return;
      const value = describe(await response.json(), document.body?.dataset?.mode);
      if (!value) return;
      state.latest = value; banner.hidden = !value.message; banner.textContent = value.message;
      banner.classList.toggle('error', value.state === 'failed');
      if (value.generatedAt && value.generatedAt !== lastReady) {
        lastReady = value.generatedAt;
        document.dispatchEvent(new CustomEvent('cloud-sync-ready', {detail: value}));
      }
    } catch { /* Keep the current data and truthful status during a network interruption. */ }
    finally { polling = false; }
  }
  state.check = check;
  check(); setInterval(check, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
})(typeof window === 'undefined' ? globalThis : window);
