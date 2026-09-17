# 常见问题

> ⚠️ **本文档继承自上游项目，描述的是上游的默认部署方式。**
> 本分支（`xianyu-auto-reply-simple`）是**纯本地部署**，实例名 / 端口 / 编排文件都不同，**照抄本文的命令会失败**。
> 本项目的部署与运维请看 [docs/handoff/HANDOFF-PROMPT.md](handoff/HANDOFF-PROMPT.md) 与 [docs/DESIGN-REQUIREMENTS.md](DESIGN-REQUIREMENTS.md)。

> 返回：[README](../README.md) ｜ 相关：[部署与运行指南](deployment.md) ｜ [配置说明](configuration.md) ｜ [使用指南](usage.md)

## 端口被占用

- Docker Compose：修改 `docker-compose.yml` 或 `docker-compose-cn.yml`（**本分支已删除**）中的端口映射。
- 本地运行：修改 `API_PORT` 环境变量，或调整 `global_config.yml` 中的 `AUTO_REPLY.api.port`。

## 数据库连接失败

检查 `data/` 目录和数据库文件权限，确保应用有读写权限；如使用自定义路径，确认 `DB_PATH` 配置正确。

## WebSocket 连接失败

检查网络和防火墙设置，并确认闲鱼账号 Cookie 仍然有效。

## Playwright 浏览器缺失或安装卡住

本地运行需要安装 Chromium：

```bash
source venv/bin/activate
playwright install chromium
```

如网络较慢，可尝试配置可用的下载镜像后再安装。

## Shell 脚本执行错误（Linux/macOS）

如果遇到 `bad interpreter` 错误，说明脚本行结束符格式不正确：

```bash
sed -i 's/\r$//' scripts/docker-deploy.sh
chmod +x scripts/docker-deploy.sh
./docker-deploy.sh
```

或直接使用：

```bash
bash scripts/docker-deploy.sh
```

## Docker 容器启动失败

如果遇到 `exec /app/entrypoint.sh: no such file or directory` 错误：

```bash
docker compose down
docker compose build --no-cache
docker compose up -d
```

## Windows 系统部署

Windows 用户建议直接使用批处理脚本：

```cmd
scripts/docker-deploy.bat
```
