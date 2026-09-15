# L4 施工笔记（踩过的坑 + 验证方法）

> 这份文件是给后续每一轮施工用的。踩过的坑都写在这里，别重复。

---

## 一、⚠️ HTML 块切割必须断言标签平衡

**坑**：用 `s.indexOf('<div', i)` 做深度遍历找块的结束位置，会**越过块边界**——
它是在整篇文档里向前搜索的，块内没有下一个 `<div` 时它会找到后续章节的 div，
把别人的 `</div>` 当成自己的，于是删多/删少，**HTML 嵌套静默损坏**。

**症状**：DOM 里 class 全对（`about-section` 有 `active`、`dashboard-section` 是 `display:none`），
但**渲染区不跟着切换**，看起来像"页面卡住不动"。

**实际后果**：第一次施工时 `<div>`=1426 / `</div>`=1427，多了一个闭合标签。

**规则**：
1. 深度遍历必须**从块自身的开标签**起算（`i = idx`，不是 `idx + 4`）
2. 切割前后**必须断言 `<div>` 与 `</div>` 数量差不变**，不平衡就拒绝写盘
3. 正确工具见 `evidence/branding-scrub/_tool-remove-html-block.js`（带断言，支持 `--dry`）

**自查命令**：
```powershell
# ORIGINAL 与 CURRENT 的 <div>/</div> 数量差必须相同
node _divcheck.js <原文件> <改后文件>
```

---

## 二、headless 截图会拿到旧帧

`Page.captureScreenshot` 在 headless Edge 下可能返回**上一次布局的合成帧**。
核对 DOM 与截图像不一致时，先怀疑截图，别怀疑代码。

**已试无效**：viewport 抖动、rAF 等待、真实鼠标事件、`--run-all-compositor-stages-before-draw`。
**可靠的**：**全新导航后的首帧截图**（`goto` 之后立刻 `shot`）。

**结论**：页面级验证用「goto → shot」；区块级验证**以 DOM 为准**（`innerText`/`querySelectorAll`/`getComputedStyle`）。

---

## 三、测试容器登录：别跟验证码死磕

登录验证码 TTL 短，而"截图 → 我识别 → 提交"至少要两个来回，经常过期。

**正解**：这是**应用已有的正规设置**，不是代码开关——
`system_settings` 表里的 `login_captcha_enabled`（默认 `true`）：

```python
# 在测试容器里执行
import sqlite3
c = sqlite3.connect('/app/data/xianyu_data.db')
c.execute("insert into system_settings(key, value) values('login_captcha_enabled','false') "
          "on conflict(key) do update set value='false'")
c.commit()
```

之后 `GET /api/login-captcha-enabled` 返回 `{"enabled":false}`，登录页不再显示验证码。

> 📌 **顺带发现（记入 S3）**：compose 里的 `CAPTCHA_ENABLED` 环境变量**代码里根本没读**
> （`grep CAPTCHA_ENABLED reply_server.py` → 0 命中），是死配置。
> 真正生效的是上面这个 DB 设置。

---

## 四、测试容器与线上的隔离矩阵

| 项 | 线上 | 测试 |
|---|---|---|
| 容器名 | `xianyu-auto-reply-fix` | `xianyu-l4-test` |
| 网络 | host | **bridge** |
| Web / VNC 端口 | 8090 / 8092 | **8095 / 8097** |
| /app 挂载源 | `Z:\_NAS\_config\xianyu-auto-reply-fix` | `Z:\_NAS\_config\xianyu-l4` |
| 数据 | 生产库 | **全新空库** |
| 账号 cookie | 言情诗心 | **0 个 —— 不可能登录真实账号** |
| 登录凭据 | admin/asd12345610xy | admin/admin123 |
| restart | unless-stopped | **no** |
| 镜像 | aac7abfa1333 | `xianyu-l4-base:prod`（同一个镜像） |

> **铁律**：源码唯一真相是 `G:\AI\dsh_projectWorkArea\xianyu-l4`（git 管理）。
> `Z:\_NAS\_config\xianyu-l4` 只是**运行副本**。**P7 之前绝不碰线上 bind-mount。**

---

## 五、部署同步

```powershell
robocopy 'G:\AI\dsh_projectWorkArea\xianyu-l4' 'Z:\_NAS\_config\xianyu-l4' /E `
  /XD .git __pycache__ data logs backups browser_data trajectory_history update_backup static\uploads `
  /XF *.log
# 删除项要单独删（robocopy /E 不删目标端多余文件）
Remove-Item 'Z:\_NAS\_config\xianyu-l4\static\css\about.css' -Force -ErrorAction SilentlyContinue
Remove-Item 'Z:\_NAS\_config\xianyu-l4\static\userscripts' -Recurse -Force -ErrorAction SilentlyContinue
```

重启测试容器：
```bash
cd /mnt/sda1/_NAS/_config/xianyu-l4
docker compose -f docker-compose-test.yml -p xianyu-l4-test restart
```

> ⚠️ `Z:` 盘符会掉。掉了就用 UNC：`\\10.0.0.1\sda1\_NAS\_config\xianyu-l4`
> 或 `cmd /c "net use Z: \\10.0.0.1\sda1 /persistent:yes"`。

---

## 六、行数怎么数（必须用这个口径）

**`\n` 计数**，不是 `Get-Content | Measure-Object -Line`（后者会少算，对不上计划里的数字）。

```js
function lines(p){ const s=fs.readFileSync(p,'latin1'); let n=0;
  for(let i=0;i<s.length;i++) if(s.charCodeAt(i)===10) n++;
  return n + (s.length && s.charCodeAt(s.length-1)!==10 ? 1 : 0); }
```

**基线（S0 冻结，已验证）**：`.py = 85,212 行 / 53 文件`（与 PLAN 里的"现状 85,212"完全一致）

---

## 七、每次改动的收尾清单

- [ ] `git status` 只包含预期文件
- [ ] Python 改动 → `docker exec xianyu-l4-test python3 -m py_compile /app/<file>.py`
- [ ] HTML 改动 → 断言 `<div>`/`</div>` 平衡
- [ ] 同步到 `Z:\_NAS\_config\xianyu-l4`（含删除项）
- [ ] 重启测试容器 → 等 `(healthy)`
- [ ] 截图 + 识图验证：登录页 / 仪表盘 / 本次改动涉及的页面
- [ ] DOM 级断言（数量为 0 之类的硬指标）
- [ ] 阶段提交 + 详细 commit message
