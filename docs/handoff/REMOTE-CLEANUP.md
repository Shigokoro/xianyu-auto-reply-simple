# 移除不受信任的第三方介入（2026-09-16 第二波）

> 🕓 **历史快照（写于 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 用户目标（原话）：「**当前目的是排除不受信任的第三方介入**」，
> 并明确：卡券只需要本地创建（不要远端发卡）、商品详情只从闲鱼获取、QQ 通知这类硬编码别人服务器的渠道不要。

## 1. 全量审计结果（源码级扫描，排除 docs/data/logs/browser_data）

### A. 平台必需 —— 保留
`www.goofish.com`(59) · `h5api.m.goofish.com`(25) · `passport.goofish.com`(18) · `seller.goofish.com`(4)
`stream-upload.goofish.com`(2) · `h5.m.goofish.com`(1) · `login.taobao.com`(1) · `g.alicdn.com`(1)
`log.mmstat.com`(1，平台页面自身埋点) · `localhost`/`127.0.0.1`/`0.0.0.0`

### B. 用户自配（填自己的 key/地址才生效）—— 保留
`dashscope.aliyuncs.com`(AI，默认关) · `generativelanguage.googleapis.com`(Gemini，可选)
`api.day.app`(Bark) · `api.telegram.org` · `qyapi.weixin.qq.com` · `open.feishu.cn` · `oapi.dingtalk.com`
`example.com` / `your-domain.com` / `your-server.com` / `api.example.com`（纯占位示例）

### C. 不受信任的第三方 —— 已全部移除（见 §2）
| 目标 | 位置 | 性质 |
|---|---|---|
| `116.196.116.76/yifan.php` | `config.py` / `global_config.yml` / `XianyuAutoAsync.py` ×2 / `static/index.html` 占位符 ×2 | 作者中转服务器（亦凡API） |
| `price.78shuk.top/dockapiv3/order/create` | `XianyuAutoAsync.py` ×2 | 亦凡API 实际下单接口 |
| `36.111.68.231:3000/sendPrivateMsg` | `XianyuAutoAsync.py` + `utils/notification_dispatcher.py` | 「QQ通知」渠道 → 别人搭的 QQ 机器人服务器 |
| `selfapi.zhinianboke.com/api/getItemDetail` | `global_config.yml` | 第三方"商品详情"API（且是**死配置**：无代码读取） |
| `api.ipify.org` | `XianyuAutoAsync.py` / `kernel/slider_stealth.py` | 出网 IP 探测（第三方） |
| `cdn.jsdelivr.net` | `static/index.html` | 前端外部 CDN（chart.js） |
| `via.placeholder.com` | `static/js/app.js` ×2 | 第三方占位图 |

## 2. 处置明细

| # | 内容 | 做法 |
|---|---|---|
| 1 | 远端发卡卡券类型 `api`(API接口) + `yifan_api`(亦凡API) | 前后端全删：`static/index.html` 两个表单的 option 与字段块、`static/js/app.js` 12 处分支/回填/校验/徽章、`XianyuAutoAsync.py` 分发分支 + `_get_api_card_content` / `_get_yifan_api_card_content` / `_call_yifan_api_with_account` / `_ask_for_recharge_account` / `_replace_api_dynamic_params` / `_recursive_replace_params` + `handle_message` 里"等买家输入充值账号"状态机 + `db_manager.update_order_yifan_status` + `config.py`/`global_config.yml` 的 `YIFAN_API` 段。**只留本地三种：固定文字 / 批量数据 / 图片** |
| 2 | QQ 通知渠道 | 删 `utils/notification_dispatcher._send_qq_notification` 与分支、`XianyuAutoAsync._send_qq_notification`、别名映射、`app.js` 的 `channelTypeConfigs.qq` 与旧格式兼容分支、`reply_server.NotificationChannelIn.type` 默认值 `qq`→`webhook` |
| 3 | 出网 IP 探测 | 默认值置空（`XY_OUTBOUND_IP_PROBE_URL` 不设=不探测=跳过一致性检查）；要恢复自建端点时显式设置该环境变量 |
| 4 | 商品详情 | 只走闲鱼浏览器链路（`_fetch_item_detail_from_browser`，本来就是）；删掉 `global_config.yml` 里没人读的 `ITEM_DETAIL.auto_fetch.api_url` 死配置 |
| 5 | chart.js | 下载到 `static/lib/chart.js/chart.min.js`（205,399 字节），`index.html` 改本地引用 |
| 6 | 图片占位 | `static/js/app.js` 改为内联 `data:image/svg+xml;base64,...` 常量 `ITEM_IMAGE_PLACEHOLDER` |

## 3. 回归守卫

新增 `tests/test_no_third_party.py`（4 例）：
1. 全仓源码不得出现 `116.196.116.76` / `price.78shuk.top` / `36.111.68.231` /
   `selfapi.zhinianboke.com` / `api.ipify.org` / `via.placeholder.com` / `cdn.jsdelivr.net` /
   `yifan_api` / `yifan.php` / `_send_qq_notification`
2. 卡券类型下拉只允许 请选择 / `text` / `data` / `image`
3. chart.js 必须本地引用且本地文件存在
4. 商品详情只允许浏览器链路（`_fetch_item_detail_from_browser`），不得出现外部 API

> 例外：`db_manager.py` 的 `cards` / `notification_channels` **CHECK 约束里保留 `'yifan_api'`、`'qq'`**
> —— 那是历史库兼容用的库表约束，不产生任何远端调用；改它要动库、收益为零（守卫用例对此显式放行）。

## 4. 门禁与证据

见 `docs/CUTOVER-L4-PROD.md` §门禁与 `tools/gate.ps1` 输出：AST 契约 → 运行时路由表 → 容器全量用例
（含本守卫 4 例）→ 残留扫描；另有 `node --check static/js/app.js` 与部署源 md5 逐文件比对
（`tools/push.ps1`）。
