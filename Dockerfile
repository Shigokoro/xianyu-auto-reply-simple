# 使用Python 3.11作为基础镜像
# 支持通过构建参数指定镜像源（解决多架构构建时的网络问题）
# 使用方法：docker build --build-arg BASE_IMAGE=ccr.ccs.tencentyun.com/dockerp/library/python:3.11-slim-bookworm
ARG BASE_IMAGE=python:3.11-slim-bookworm
FROM ${BASE_IMAGE}

# 设置标签信息
# ★ 本项目是下游自维护分支（正式名称 xianyu-auto-reply-simple）。
#   依据 AGPL-3.0，上游归属与许可声明**原样保留**，另用 OCI 标准标签标明本分支身份。
LABEL org.opencontainers.image.title="xianyu-auto-reply-simple"
LABEL org.opencontainers.image.description="闲鱼管理系统（xianyu-auto-reply-simple）—— 自维护分支"
LABEL org.opencontainers.image.licenses="AGPL-3.0"
LABEL upstream.repository="https://github.com/GuDong2003/xianyu-auto-reply-fix"
LABEL upstream.author="GuDong2003"
LABEL license="仅供学习与研究使用，禁止商业用途"

# 设置工作目录
WORKDIR /app

# 设置环境变量
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV TZ=Asia/Shanghai
ENV DOCKER_ENV=true
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Debian 源：用中科大镜像（本机在国内网络实测可用、构建成功率最高），并保留重试。
# ★ 不再沿用上游那套「https://deb.debian.org」——那是为另一个网络环境写的。
RUN sed -i 's|http://deb.debian.org|https://mirrors.ustc.edu.cn|g; s|https://deb.debian.org|https://mirrors.ustc.edu.cn|g' /etc/apt/sources.list.d/debian.sources

# 安装系统依赖（包括Playwright浏览器依赖）
RUN apt-get -o Acquire::Retries=5 update && \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        # 基础工具
        nodejs \
        npm \
        tzdata \
        curl \
        ca-certificates \
        # 图像处理依赖
        libjpeg-dev \
        libpng-dev \
        libfreetype6-dev \
        fonts-dejavu-core \
        fonts-liberation \
        # Playwright浏览器依赖
        libnss3 \
        libnspr4 \
        libatk-bridge2.0-0 \
        libdrm2 \
        libxkbcommon0 \
        libxcomposite1 \
        libxdamage1 \
        libxrandr2 \
        libgbm1 \
        libxss1 \
        libasound2 \
        libatspi2.0-0 \
        libgtk-3-0 \
        libgdk-pixbuf2.0-0 \
        libxcursor1 \
        libxi6 \
        libxrender1 \
        libxext6 \
        libx11-6 \
        libxft2 \
        libxinerama1 \
        libxtst6 \
        libappindicator3-1 \
        libx11-xcb1 \
        libxfixes3 \
        xdg-utils \
        # ★ 虚拟显示与 VNC（人工滑块接管）：缺 x11vnc 时 entrypoint 只在启动日志里
        #   打一句「VNC 服务器启动失败」就继续，运行时唯一症状是「VNC 连不上」——
        #   本次实测踩过（Xvfb 在跑、端口不在听、日志只有一行 command not found）。
        #   门禁已加「VNC 可用」检查防回归。x11-xserver-utils 提供 xsetroot（桌面底色）。
        xvfb \
        x11vnc \
        novnc \
        websockify \
        fluxbox \
        x11-xserver-utils \
        # OpenCV运行时依赖
        libgl1 \
        libglib2.0-0 \
        && apt-get clean \
        && rm -rf /var/lib/apt/lists/* \
        && rm -rf /tmp/* \
        && rm -rf /var/tmp/*

# 设置时区
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# 验证Node.js安装并设置环境变量
RUN node --version && npm --version
ENV NODE_PATH=/usr/lib/node_modules

# 复制requirements.txt并安装Python依赖
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple&& \
    pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 复制项目文件
COPY . .

# 安装Playwright浏览器（必须在复制项目文件之后）
RUN playwright install chromium && \
    playwright install-deps chromium && \
    CHROME_BIN="$(find /ms-playwright -type f -path '*/chrome-linux*/chrome' | head -n 1)" && \
    test -n "$CHROME_BIN" && \
    ln -sf "$CHROME_BIN" /usr/bin/chromium && \
    ln -sf "$CHROME_BIN" /usr/bin/chromium-browser && \
    ln -sf "$CHROME_BIN" /usr/bin/google-chrome

# 创建必要的目录并设置权限
RUN mkdir -p /app/logs /app/data /app/backups /app/static/uploads/images && \
    chmod 777 /app/logs /app/data /app/backups /app/static/uploads /app/static/uploads/images

# 配置系统限制，防止core文件生成
RUN echo "ulimit -c 0" >> /etc/profile

# 注意: 为了简化权限问题，使用root用户运行
# 在生产环境中，建议配置适当的用户映射

# 暴露端口
EXPOSE 8090
EXPOSE 8092

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8090/health || exit 1

# 复制启动脚本
# 复制启动脚本和调试工具
COPY entrypoint.sh /app/entrypoint.sh
COPY debug-xvfb.sh /app/debug-xvfb.sh

# 设置执行权限（使用多种方式确保权限正确）
RUN chmod +x /app/entrypoint.sh /app/debug-xvfb.sh && \
    chmod 755 /app/entrypoint.sh /app/debug-xvfb.sh && \
    ls -la /app/entrypoint.sh /app/debug-xvfb.sh

# 启动命令
CMD ["/app/entrypoint.sh"]
