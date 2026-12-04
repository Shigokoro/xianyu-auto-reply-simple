# 发版与标签归档

> 返回：[README](../README.md) ｜ 相关：[部署与运行指南](deployment.md) ｜ [配置说明](configuration.md)

本分支不再使用上游的 `release_precheck.py`、`generate_update_manifest.py` 或热更新清单。
版本以 `static/version.txt` 为唯一来源，发版通过 Git 标签归档。

## 引用模型

| 引用 | 含义 | 更新方式 |
| --- | --- | --- |
| `main` | 当前开发分支 | 正常提交与 push |
| `vX.Y.Z` | 一次归档版本，内容不可变 | 每个版本创建一次 annotated tag |
| `latest` | 指向最近一次归档版本 | 每次发版强制移动到新版本 tag |

`vX.Y.Z` 与 `latest` 指向同一个提交；`latest` 只作为「最近归档」的快捷引用，不替代版本号。

## 发版步骤

1. 修改代码并更新 `static/version.txt`（例如 `v1.2.2`）。
2. 更新必要的文档与测试，运行门禁：

   ```bash
   python tools/api_contract.py check
   pwsh -File tools/gate.ps1
   ```

3. 提交到 `main`：`git add ... && git commit -m "release: v1.2.2"`。
4. 创建并推送标签：

   ```bash
   python tools/release_archive.py --push
   ```

   脚本会校验 `static/version.txt`、要求工作树干净、创建 `vX.Y.Z` 与移动 `latest`，然后推送 `main` 和两个标签。

5. 验证远端引用：

   ```bash
   git ls-remote --tags origin
   ```

## 自动归档

`.github/workflows/auto-release.yml` 在 `main` 上 `static/version.txt` 变化时执行同一套标签归档逻辑：
版本 tag 不存在则创建，`latest` 每次强制移动；不创建 GitHub Release，也不生成 `update_files.json`。

## 注意

- 已存在的版本 tag 不允许移动；需要修正版本时发布新版本号。
- 公开仓库不包含内部交接/审计记录，发布前请确认没有把 `backups/`、`data/`、`logs/`、真实 Cookie 或账号信息带入提交。
