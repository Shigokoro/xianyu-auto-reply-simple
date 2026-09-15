# 方案 C 执行记录（分阶段重写 reply_server.py）

> 目标不是"减到 45k"（实测不可达，见 `docs/S1-STATUS.md`），
> 而是把 216 条路由收成单一错误出口 + 薄适配层，同时**一条能力都不丢**。

## 硬约束（每批都必须满足）

1. `python tools/api_contract.py check` 必须通过 —— 基线冻结的是 C1 之前的 216 条路由：
   路径 / 方法 / 鉴权要求 / 请求模型 / 响应模型 / 响应键 / 错误码；
2. 测试容器全量用例必须全过（当前 **275**）；
3. WebUI 识图复核受影响页面；
4. 内核 `kernel/` 零改动；P7 之前不碰线上 bind-mount。

## C1（1/n）· 统一错误出口 —— 已完成

### 交付

| 文件 | 作用 |
|---|---|
| `api/errors.py`（75 行） | `ApiError`（业务可直接抛）+ 未捕获异常出口，返回 `{"detail": str(e)}` + 500 |
| `api/__init__.py` | 保留 P2 的目标布局记录 + 标注与计划的实测偏差 |
| `tools/api_contract.py` | 契约门禁：snapshot / check / diff |
| `tools/strip_500_boilerplate.py` | 剥离「try 包全身 + except 抛 500」样板，带三条自校验 |
| `docs/api-contract-baseline.json` | 216 条路由的冻结契约 |

### 为什么这一刀是安全的

旧代码每条路由都手写：

```python
try:
    <body>
except HTTPException:
    raise
except Exception as e:
    raise HTTPException(status_code=500, detail=str(e))
```

注册全局出口后，未捕获异常返回的 JSON 与状态码**逐字节相同**；
而 `except HTTPException: raise` 本来就是原样抛出。**非 500 的 except 一律保留**。

`tests/test_api_error_outlet.py` 用决定性对比证明了这一点：
同一条路由分别用旧写法与新出口抛同一个异常，断言 `new.json() == old.json()`。

### 实测收益

* `reply_server.py` **15,005 → 14,698 行**（−307），剥离 62 个 try 块 / 覆盖 60 条路由；
* 仍剩 17 条路由带"非样板"handler（含 400/403/404 业务分支或自定义日志）—— 属 C1(2/n) 的范围；
* 全仓生产代码 78,770 行。

### ★ 险些造成静默损坏的经过（必须留档）

剥离工具第一版把函数体缩进**打到了第 0 列**：

```python
def delete_card(card_id: int, ...):
    """删除卡券"""          # ← 只剩 docstring，函数"合法"但空了
from db_manager import db_manager      # ← 逻辑变成模块级语句，import 时就会炸
```

`ast.parse` **依然通过**，所以语法检查不会报警 —— 是契约门禁先报了 110 条
「响应键丢失」，才顺着查出来的。两处修正：

1. 剥离时只上移**一层**（`l[4:]`），第一版错写成 `l[body_indent:]`（整段左移）；
2. 写入前必须过三条自校验：
   * 把 Try 外壳"展开"后，**逐路由的语句类型序列必须与变换前完全一致**；
   * 任何路由函数不得只剩 docstring；
   * 全文可解析。

顺带修了自校验自身的一个坑：路由身份原本用 `name@行号` 做 key，
而减行必然让行号漂移 → 全部误判为"路由消失"。改为 `方法 + 路径`。

### 另一个反复踩的坑（第 4 次）

断言"某写法已消失"时**不能用文本匹配** —— 我在 `reply_server.py` 里写的解释性注释
正好包含了那行旧代码，于是断言假失败。改为调用剥离工具自己的检测器：
「可安全剥离的样板数必须为 0」，既准确又与实现同步。

## 后续批次

| 批次 | 内容 | 预估 |
|---|---|---|
| C1(2/n) | 剩下 17 条带业务分支的 handler 收敛到 `ApiError` | −150 ~ −250 |
| C2 | 127 条 ≤30 行路由改通用 CRUD 工厂（需逐家族核对响应形状） | −1,000 ~ −1,600 |
| C3 | 34 条中大型路由（含 627 行人工发货）拆 `services/` + `domain/` | 减行有限，主要收益是可测性 |

> 每批都要跑契约门禁 + 275 用例 + WebUI 识图。**任何一批不达标就不进入下一批。**
