# CK + 晴屋项目 · 任务台账

> 导出时间：2026-12-03
> 仓库：`tdbxg/ck-mtg-buylist-viewer`
> 线上：https://tdbxg.github.io/ck-mtg-buylist-viewer/

---

## 一、项目概述

一个纯静态的 MTG 买取（收购价）聚合与对比站点，托管在 GitHub Pages，数据由两个 GitHub Actions 工作流定时刷新：

| 工作流 | 负责 | 频率 |
| --- | --- | --- |
| `update-buylist.yml` | CK（Card Kingdom）买价数据 | 每小时 |
| `update-hareruya.yml` | 晴屋（Hareruya）买价 + Card Rush + 对比表 | 每 30 分钟（收购价）/ 每小时（X 公告） |

---

## 二、页面清单（全部已上线）

| 页面 | 路径 | 状态 | 说明 |
| --- | --- | --- | --- |
| CK 买价主页面 | `/` | ✅ 上线 | CK 买价清单、图片识别、导出 |
| CK 监测页（C11） | `/watch/` | ✅ 上线 | 精确版本库存监测、Watchlist、通知 |
| 晴屋收购价 | `/hareruya.html` | ✅ 上线 | 晴屋全量收购价 + 搜索 |
| 日本店铺收购价对比 | `/cardrush.html` | ✅ 上线 | Card Rush + 晴屋并排比价 |
| 晴屋涨跌 | `/hareruya-movers.html` | ✅ 上线 | 买价变动排行 |
| 晴屋机会 | `/hareruya-opportunities.html` | ✅ 上线 | CK 零售 → 晴屋买取套利 |
| X 公告 | `/social.html` | ✅ 上线 | 官方 X 买取公告 |

---

## 三、已完成任务

### 阶段 1 · CK 监测页部署（C11）
- [x] 从价目全量构建监测目录：**155,412** 个精确版本
- [x] 卡图覆盖率 **99.4%**（154,423/155,412，Scryfall 图片）
- [x] 客户端 gzip 解压（`DecompressionStream` + pako 兜底）
- [x] Watchlist / 库存变化通知 / 刷新版本号机制
- 提交：早期 `watch/` 相关

### 阶段 2 · 晴屋 UI 优化（五个方向）
- [x] **性能**：快速包（`hareruya_prices_fast.json.gz`，10,162 条）+ 全量包（86,815 条）两段加载
- [x] **视觉**：hover 效果、数据新鲜度标签、移动端适配
- [x] **移动端**：缩略图 78×109、响应式布局
- [x] **默认筛选**：默认「只看可买」
- [x] **数据标注**：采集时间、新鲜度、来源

### 阶段 3 · Card Rush 接入 + 日本店铺对比
- [x] 全量抓取 Card Rush 买取表：**50,306** 条（`cardrush.media` Next.js SSR）
- [x] 精确匹配到 Scryfall 印次：**25,301** 条（49.8%）
- [x] 无法唯一确定的正版原则：同名多版本直接丢弃
- [x] 新建对比页 `cardrush.html`：「日本店铺收购价」Tab
- [x] 对比数据改为**并集**（晴屋 61,365 + Card Rush 24,251，总 **69,123** 条）
- 提交：`402967b` 等

### 阶段 4 · 中文本地化
- [x] 分类下拉标签日文 → 中文
- [x] 卡名：中文名为主标题、英文为副标题
- [x] 品相/稀有度/工艺 中文标签
- 提交：`a8c41b3`、`323241e`、`d234634`

### 阶段 5 · 错配修复（用户反馈驱动）
- [x] **Force of Will 银卷闪**：去掉 `lang=="en"` 硬过滤 + 工艺标记（`シルバースクロール`→silverscroll 等）
- [x] **双彩虹序列化**：`ダブルレインボウ`→doublerainbow，序列化版编号带 `z` 后缀（如 `#731z`）
- [x] **老系列编号错配**：LEA/LEB/2ED/3ED/4ED 等用晴屋自己的字母序，与 Scryfall 不符 → SKU 编号解析后**校验卡名**，不符则丢弃回退
- [x] 全量审计：名字/闪别/工艺一致性错配 **0**（1,494 条「不一致」全是 Universes Beyond 换皮名）
- 提交：`f782546`、`3e26245`、`1659eee`

### 阶段 6 · 晴屋解析覆盖率提升（34% → 70.7%）
- [x] 从「只按名字」→「**系列+编号+闪别**精确定位」：34% → 62%
- [x] `foil=null`（日文版）处理：优先非闪、无则闪：62% → 64%
- [x] 特殊促销系列映射：`Pスタンプ_XX`→p{X}预发布、`PWシンボル付き再版`→plst、`大判カード`→oversized、`CMA17`→cma、`Summer`→sum：64% → 66.7%
- [x] 当前：**61,365 / 86,815（70.7%）**
- 提交：`3568006`、`b782e50`、`7394f68`、`acf09db`

### 阶段 7 · SKU 回填（解决无编号）
- [x] 发现买取页内嵌 `content_id` SKU（`{pid}_{系列}{F}{编号}{语言}{品相}`）
- [x] 抓取 **24,526** 个商品 → 命中 **20,298** 个 SKU（82.8%）
- [x] 解析覆盖：字母后缀（`0045c`）、分体卡（`135a/135b`）、6 字符系列码（`PREAFR`）
- [x] 净增唯一卡：+2,739（大部分无编号条目是重复卡，名字缓存已解析）
- 提交：`01f9ca2`、`c0f9613`

### 阶段 8 · 中文名搜索
- [x] Card Rush 对比页：搜索加入 `cn`（中文名）
- [x] 晴屋页：新增 `hareruya_cn.json.gz`（productId→中文名，**74,429/86,815** 覆盖），搜索加入 `cn`
- [x] 工作中加入中文名解析步骤（`add_hareruya_cn.py`）
- [x] 搜索框提示更新为「中文 / 英文 / 日文牌名」
- 验证：搜「玛洛」「莫黎墨」「molimo」「マロー」均命中
- 提交：`126cf2a`、`1a6bce4`

### 阶段 9 · 数据来源文档
- [x] 整理晴屋 / Card Rush / Scryfall / CK 的服务名、端点、字段映射（挂牌价/库存/收购价/时间戳）
- 已在对话中交付（未落文件）

---

## 四、进行中 / 受阻

### 挂牌价 + 库存全量采集（`collect_hareruya_sales.py`）
- 目标：晴屋 **63,754** 个商品页的挂牌价（NM/SP/MP/HP 四品相）+ 库存
- 现状：**已暂停**，仅抓到 40 个
- 障碍：
  1. 商品页 `/products/detail/` 有机器人检测 → `urllib` 裸指纹 403
  2. 已用 **curl_cffi Chrome 指纹**解决（403 → 200）✅
  3. 但还有**按 IP 频率限流**：约 40-100 请求后封禁（403），curl_cffi 绕不过
- 已实现的三个方案：
  - ✅ 低频（单线程 + 可配置延迟）
  - ✅ curl_cffi 浏览器指纹
  - ⏳ 代理池（代码就绪，`proxies.txt` / `HARERUYA_PROXIES`，**缺代理节点**）
- 提交：`ddd6457`、`4dd2a7e`

---

## 五、计划 / 待办

### 5.1 挂牌价 + 库存采集（优先级：中）
- [ ] 需要代理池节点（或接受 5-7 天低频慢跑）
- [ ] 抓完后 `merge_hareruya_sales.py` 合并进 `hareruya_prices.json`
- [ ] UI 展示库存（payload 已带 `stock` 字段，页面还没渲染）

### 5.2 接入其他日本店铺（优先级：中）
- [ ] 遊々亭 `https://yuyu-tei.jp/`（未探测）
- [ ] 駿河屋 `https://www.suruga-ya.jp/`（未探测）
- [ ] トレトク（未探测）
- [ ] BIG MAGIC（已确认 Cloudflare 403，不可用）

### 5.3 数据质量长尾（优先级：低）
- [ ] 剩余未解析 **25,450** 条晴屋条目：
  - ~17,000 无收藏编号（需详情页或代理）
  - ~6,500 特殊促销系列（`流星マーク`/`DCIマーク`/`MB1`/`ZNL` 等，映射困难）
  - 少量真歧义

### 5.4 其他
- [ ] 挂牌价+库存纳入定时刷新（目前收购价每日刷新，挂牌价+库存是快照）
- [ ] 晴屋涨跌 / 机会页的持续观察

---

## 六、数据源速查

| 店铺 | 站点 | 采集方式 | 数据文件 |
| --- | --- | --- | --- |
| 晴屋 Hareruya | `hareruyamtg.com` | 网页抓取（买取页 + 商品页） | `hareruya_prices.json` |
| Card Rush | `cardrush.media` | Next.js SSR（`__NEXT_DATA__`） | `cardrush_buylist_raw.json.gz` |
| CK Card Kingdom | `cardkingdom.com/buylist` | 公开价目 | `data.json.gz` |
| Scryfall | `scryfall.com/docs/api` | 官方 API + Bulk | `.cache/hareruya-scryfall/` |

**晴屋字段覆盖**：收购价 ✅ 全量｜时间戳 ✅ 全量｜挂牌价 ⚠️ 4,419 条｜库存 ❌ 未采

---

## 七、关键文件与提交

| 类型 | 文件 |
| --- | --- |
| 对比页 | `cardrush.html` / `cardrush.js` / `cardrush.css` |
| 晴屋页 | `hareruya.html` / `hareruya.js` / `hareruya.css` |
| 监测页 | `watch/index.html` / `watch/app.js` |
| 对比构建 | `scripts/build_cardrush_hareruya_compare.py` |
| 匹配 | `scripts/match_cardrush_buylist.py` |
| SKU 采集 | `scripts/collect_hareruya_skus.py` |
| 挂牌价+库存 | `scripts/collect_hareruya_sales.py` / `scripts/merge_hareruya_sales.py` |
| 中文名 | `scripts/add_hareruya_cn.py` |
| 工作流 | `.github/workflows/update-hareruya.yml` |

**最近关键提交**：`1a6bce4`（中文搜索提示）→ `4dd2a7e`（curl_cffi 抓取）→ `126cf2a`（中文搜索）→ `ddd6457`（挂牌价+库存管道）→ `1659eee`（老系列错配修复）→ `c0f9613`（SKU 回填）

---

## 八、已知限制

1. **Card Rush 买取表无编号**（74%），只能靠名字+系列匹配，47% 因多版本丢弃。
2. **晴屋老系列编号体系不同**（字母序 vs Scryfall 颜色序），只能用名字校验兜底。
3. **商品页强反爬**：curl_cffi 解决指纹，但频率限流需代理池。
4. **挂牌价/库存是快照**，非实时；收购价才是每日刷新。
