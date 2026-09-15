# P5 真候选集（由 213 条活基线重算，取代过期盘点文档）

生成：2026-09-16 · 只读脚本（基线键 = `METHOD /path`）

| 项 | 数 |
|---|---|
| 契约基线条目 | 216 |
| **前端 0 命中 且 后端仅定义处 1 次** | **10** |

## 真候选清单（前端完全无引用、后端无内部调用者）

- `GET /api/chat/items/{cid}  (handler=get_account_items, line=13399, refs=1)`
- `GET /items/{cid}  (handler=get_items_list, line=8420, refs=1)`
- `GET /keywords-export/{cid}  (handler=export_keywords, line=8461, refs=1)`
- `POST /api/chat/disconnect/{cid}  (handler=disconnect_chat_account, line=12856, refs=1)`
- `POST /api/chat/keywords/{cid}/copy  (handler=copy_item_keywords, line=13370, refs=1)`
- `POST /keywords-import/{cid}  (handler=import_keywords, line=8548, refs=1)`
- `POST /keywords-with-item-id/{cid}  (handler=update_keywords_with_item_id, line=8335, refs=1)`
- `PUT /default-replies/{cid}  (handler=update_default_reply, line=7112, refs=1)`
- `PUT /system-settings/{key}  (handler=update_system_setting, line=7679, refs=1)`
- `PUT /user-settings/{key}  (handler=update_user_setting, line=10817, refs=1)`

> 判定：前端检索 = 完整路径字面量 或 末段片段（含动态拼接兜底）；后端 = handler 名在全仓 .py 出现次数 ≤ 1（仅定义处）。任一命中即视为"在用"，保留（宁少勿错）。

## ⚠️ 本表是**初筛**，不是删除清单（必须逐条复核后再删）

**已知漏检**：凡以参数结尾的路由（`/{cid}`、`/{key}` …），前端多写成 `前缀 + 变量`（如 `'/items/' + cid`），
本次脚本只查了「完整路径」与「末段片段」，末段是 `cid`/`key` 这类 3 字符片段时被跳过 → **会把这些在用路由误判成无引用**。

**因此以下几条高度可疑（很可能在用，删了会坏功能）**：
- `POST /api/chat/disconnect/{cid}` —— 盘点文档已明确标注它为**在用**（`/api/chat/${endpoint}/${cid}`）
- `POST /api/chat/keywords/{cid}/copy`、`POST /api/chat/items/{cid}`、`GET /api/chat/items/{cid}` —— 在线客服页
- `GET /items/{cid}`、`PUT /default-replies/{cid}`、`GET /keywords-export/{cid}`、`POST /keywords-import/{cid}`、
  `POST /keywords-with-item-id/{cid}` —— 商品/自动回复/关键词页
- `PUT /system-settings/{key}`、`PUT /user-settings/{key}` —— 系统设置/用户设置页

**下一步的正确做法**（每一条都要做，缺一不可）：
1. 参数感知检索：把路径按「最后一个参数」切成**前缀**（如 `/items/`、`/system-settings/`），在前端检索该前缀 + 后端检索 handler 调用点；
2. 逐个路由在**运行中的容器日志**里查是否有历史调用（`docker logs` + 访问日志有 `【admin#1】 API请求: <path>` 行，是**最强证据**）；
3. 只有 1+2 都判定"无引用/无调用"的，才进入删除清单；否则保留。