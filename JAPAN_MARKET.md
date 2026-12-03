# 日本店铺与跨店差价

`cardrush.html` 汇总日本店铺回收报价；`opportunities.html` 独立比较同印刷版本、同语言、同闪别的 NM 售价与现金回收价。默认显示有货且近期采集的正价差，可切换全部或待核价记录。原 `hareruya-opportunities.html` 保留作为旧版页面，新导航统一进入跨店差价。

## 数据来源与范围

- 晴屋：现有公开目录和经过版本核对的售价；缺失、历史、采集失败分别保留标记。
- Card Rush：现有版本核对回收清单。
- [BIGMAGIC 秋叶原](https://stores.bigmagic.net/akihabara/buyinglist?id=1)：公开非闪清单，日英共通价格按语言拆开；不代表全店目录。
- [トレトク](https://kaitori-toretoku.jp/buypricelist/mtg)：官方精选清单；未明确闪别且该印刷有多种闪别时不参与差价。
- Dragon Star 的公开请求返回 HTTP 403，标记待接入，不记为零报价。

只有唯一版本匹配才参与价差。牌名相同、版本不同不会合并；同店同印刷的冲突价格排除；来源没提供的库存与回收限额保持未知。列表的“近期采集”不是店铺承诺更新时间。原文快照以 SHA-256 对应到报价，抓取时间独立保留，刷新页面不改报价日期。

销售来源目前为 CK 和晴屋，其余接入店铺提供回收价。CK 优先使用同 SKU、同 Scryfall ID、同闪别的较新快照；原始来源时间保留原文，不猜时区。CK 报价超过 6 小时、日本店铺超过 24 小时、汇率超过 72 小时显示待核价。缺货记录只在全部/待核价范围展示。页面默认 CK 回收按公开现金价 70% 估算，可修改；费用按每张计算。未填写的运费、税费等未扣除，正价差不代表成交利润。

## 更新和存储

`scripts/collect_japan_shops.py` 每家店最多 6 小时采集一次；失败保留上一份成功快照与时间。现有 `update-hareruya.yml` 每半小时运行，新增店铺采集之后由 `scripts/build_japan_market.py` 生成：

- `japan_shops_extra.json.gz`：新增来源报价与匹配证据。
- `japan-market.json.gz`：完整回收比较。
- `japan-opportunities.json.gz`：所有符合身份规则的正毛价差，含待核价记录。
- `japan-sources.json`：来源覆盖、报价和核对数量。

本次初始快照来自真实公开页面；新增定时任务配置发布不等于后续每次抓取成功。云端沿用每小时公开成果同步，固定提交校验后切换。浏览器使用原有 IndexedDB 与 HTTP 条件缓存，更新失败可读取上次完整快照；不需要新增付费数据库。

SLZ 图片由 `scripts/cache_card_images.py` 按确切图片 URL 与印刷 ID 缓存至本站；保留原图，`card-images.json` 记录 SHA-256。未缓存的新图片仍使用原来源。页面只读查询；关注保存在当前浏览器，不发送邮件。

## 验证

`python3 -m unittest discover -s tests -v` 覆盖唯一版本、语言与闪别隔离、来源变化、报价时效、库存、费用与图片回退。云端发布另核对公开文件哈希、HTTP 状态，并在实际浏览器验收筛选、图片加载和手机宽度。
