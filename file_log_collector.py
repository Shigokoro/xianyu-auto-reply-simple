#!/usr/bin/env python3
"""
基于文件监控的日志收集器
"""

import os
import re
import time
import threading
from collections import deque
from datetime import datetime
from typing import List, Dict, Optional
from pathlib import Path

# ★ 2026-09-17 修（根因）：日志一律走**绝对路径**落到 logs/ 目录。
#   原实现用相对路径 "realtime.log"，落到进程 CWD —— 容器里 CWD 就是 /app，也就是
#   **代码目录**的 bind mount；loguru 又配了 rotation="10 MB"，实测一天就在代码目录里
#   轮转出 ~60 MB 的 realtime.<时间戳>.log。那些文件已移入 backups/cleanup-20260917/。
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
# XY_LOG_DIR 可覆盖日志目录。用途之一：跑测试套件时指到 /tmp，避免测试日志污染生产日志
# （用例跑在生产容器里，测试的 ERROR 原本会写进当天那本日志 —— 实测约 7,500 行/天）。
_LOG_DIR = (os.environ.get("XY_LOG_DIR", "") or "").strip() or os.path.join(_PROJECT_ROOT, "logs")
_REALTIME_LOG = os.path.join(_LOG_DIR, "realtime.log")


class FileLogCollector:
    """基于文件监控的日志收集器"""
    
    def __init__(self, max_logs: int = 2000):
        self.max_logs = max_logs
        self.logs = deque(maxlen=max_logs)
        self.lock = threading.Lock()
        
        # 日志文件路径
        self.log_file = None
        self.last_position = 0
        
        # 启动文件监控
        self.setup_file_monitoring()
    
    def setup_file_monitoring(self):
        """设置文件监控"""
        # 查找日志文件
        possible_files = [
            os.path.join(_LOG_DIR, "xianyu.log"),
            os.path.join(_LOG_DIR, "app.log"),
            os.path.join(_LOG_DIR, "system.log"),
            _REALTIME_LOG,
        ]

        for file_path in possible_files:
            if os.path.exists(file_path):
                self.log_file = file_path
                break

        if not self.log_file:
            # 没找到既有文件就新建 —— 落在 logs/ 下，不放代码目录
            self.log_file = _REALTIME_LOG
            
        # 设置loguru输出到文件
        self.setup_loguru_file_output()
        
        # 启动文件监控线程
        self.monitor_thread = threading.Thread(target=self.monitor_file, daemon=True)
        self.monitor_thread.start()
    
    def setup_loguru_file_output(self):
        """设置loguru输出到文件"""
        try:
            from loguru import logger
            
            # 确保 logs 目录存在（绝对路径，见文件头说明）
            logs_dir = Path(_LOG_DIR)
            logs_dir.mkdir(parents=True, exist_ok=True)
            
            # 2026-10-07：移除 loguru 的**默认 stderr sink**（它的级别是 DEBUG）——
            #   它把每一行（含每 15 秒一轮的心跳 DEBUG）都写进容器的 stdout/stderr，
            #   由 Docker 的 json-file 驱动**无限累积**：实测 452970 行 / 105.7 MB。
            #   改为只把 WARNING 及以上送 stderr（docker logs 仍可排障，但不再膨胀）；
            #   INFO/DEBUG 全部保留在下面的文件 sink 里 —— 面板日志页读的正是文件
            #   （reply_server.py:9277 → file_log_collector.get_logs），**不读 docker**，
            #   所以本次改动不会让面板变哑。
            try:
                logger.remove(0)   # id 0 = loguru 启动时自带的默认 stderr sink
            except Exception:
                pass
            try:
                import sys as _sys
                logger.add(
                    _sys.stderr,
                    level='WARNING',
                    format='{time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{function}:{line} - {message}'
                )
            except Exception:
                pass
            
            # 添加实时日志文件输出（用于Web界面实时监控）
            logger.add(
                self.log_file,
                format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level} | {name}:{function}:{line} - {message}",
                level="INFO",
                rotation="10 MB",
                retention="3 days",
                enqueue=False,
                buffering=1
            )
            
            # 添加按日期轮转的日志文件输出到logs目录
            logger.add(
                os.path.join(_LOG_DIR, "xianyu_{time:YYYY-MM-DD}.log"),
                format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}",
                level="INFO",
                rotation="00:00",  # 每天午夜轮转
                retention="7 days",  # 保留7天
                compression="zip",  # 压缩旧日志
                enqueue=False,
                buffering=1,
                encoding="utf-8"
            )
            
            logger.info("文件日志收集器已启动（实时日志 + 按日期轮转日志）")

            # ★ 2026-10-06 加（用户指板「自动模式的日志也记录下来，即当前为 debug 等级的日志」）：
            #   上面两个 sink 都是 level="INFO" ⇒ kernel/slider_stealth.py 里 **117 条 logger.debug**
            #   一条都没落盘，其中就包含自动拖动最关键的诊断（轨迹策略/学习步数/滑动行为参数），
            #   导致"自动为什么一直失败"在日志里无法回看。
            #   这里加**独立 DEBUG sink**：只放行滑块模块（filter）、写单独文件、单独保留期，
            #   不会污染主日志；默认开启，设 XY_SLIDER_DEBUG=0 可明确关闭。
            # ★ 2026-10-06（用户指板「Debug 放行所有影响登录的部分」）：
            #   登录链路的 DEBUG 分散在下列模块，主 sink 是 INFO ⇒ 它们一条都不落盘。
            #   这里按模块前缀整批放行。**排除 db_manager**：它是 SQL 语句级噪声
            #   （SQL 日志已在 INFO 落盘），与"登录逻辑"无关，放进来只会淹掉有用的行。
            _login_debug_prefixes = (
                "kernel.slider_stealth",   # 滑块 / 验证码 / 人工等待 / 拖动轨迹
                "XianyuAutoAsync",         # token 刷新 / 风控处理 / cookie 刷新 / 密码登录编排
                "reply_server",            # 密码登录路由 / 手动刷新 / VNC 接管状态
                "qr_login",                # 扫码登录
                "qr_login_lite",
                "auth_session",            # 登录会话
                "kernel.xianyu_utils",     # cookie 解析
                "xianyu_utils",
                "utils.browser_identity",  # UA / 指纹（直接影响登录态）
            )
            if str(os.getenv("XY_SLIDER_DEBUG", "1")).strip().lower() not in ("0", "false", "no", "off"):
                logger.add(
                    os.path.join(_LOG_DIR, "xianyu_slider_debug_{time:YYYY-MM-DD}.log"),
                    format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {function}:{line} - {message}",
                    level="DEBUG",
                    filter=lambda record: str(record["name"]).startswith(_login_debug_prefixes),
                    # ★ 2026-10-06 修：本机 loguru 版本**不支持列表轮转** ——
                    #   原先写 rotation=["00:00", "50 MB"] 直接抛
                    #   TypeError: Cannot infer rotation for objects of type: 'list'
                    #   ⇒ 容器启动即崩（生产事故，已回滚）。只能给单值；
                    #   为限制放行整条登录链路后的体积，保留期收紧到 3 天。
                    rotation="00:00",
                    retention="3 days",
                    compression="zip",
                    enqueue=False,
                    buffering=1,
                    encoding="utf-8",
                )
                logger.info("登录链路 DEBUG 日志已开启：logs/xianyu_slider_debug_<日期>.log（滑块/自动回复/扫码/会话共 9 个模块；设 XY_SLIDER_DEBUG=0 关闭）")
            
        except ImportError:
            pass
    
    def monitor_file(self):
        """监控日志文件变化"""
        while True:
            try:
                if os.path.exists(self.log_file):
                    # 获取文件大小
                    file_size = os.path.getsize(self.log_file)
                    
                    if file_size > self.last_position:
                        # 读取新增内容
                        with open(self.log_file, 'r', encoding='utf-8') as f:
                            f.seek(self.last_position)
                            new_lines = f.readlines()
                            self.last_position = f.tell()
                        
                        # 解析新增的日志行
                        for line in new_lines:
                            self.parse_log_line(line.strip())
                
                time.sleep(0.5)  # 每0.5秒检查一次
                
            except Exception as e:
                time.sleep(1)  # 出错时等待1秒
    
    def parse_log_line(self, line: str):
        """解析日志行"""
        if not line:
            return
        
        try:
            # 解析loguru格式的日志
            # 格式: 2025-07-23 15:46:03.430 | INFO | __main__:debug_collector:70 - 消息
            pattern = r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) \| (\w+) \| ([^:]+):([^:]+):(\d+) - (.*)'
            match = re.match(pattern, line)
            
            if match:
                timestamp_str, level, source, function, line_num, message = match.groups()
                
                # 转换时间格式
                try:
                    timestamp = datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S.%f')
                except:
                    timestamp = datetime.now()
                
                log_entry = {
                    "timestamp": timestamp.isoformat(),
                    "level": level,
                    "source": source,
                    "function": function,
                    "line": int(line_num),
                    "message": message
                }
                
                with self.lock:
                    self.logs.append(log_entry)
            
        except Exception as e:
            # 如果解析失败，作为普通消息处理
            log_entry = {
                "timestamp": datetime.now().isoformat(),
                "level": "INFO",
                "source": "system",
                "function": "unknown",
                "line": 0,
                "message": line
            }
            
            with self.lock:
                self.logs.append(log_entry)
    
    def get_logs(self, lines: int = 200, level_filter: str = None, source_filter: str = None) -> List[Dict]:
        """获取日志记录"""
        with self.lock:
            logs_list = list(self.logs)
        
        # 应用过滤器
        if level_filter:
            logs_list = [log for log in logs_list if log['level'] == level_filter]
        
        if source_filter:
            logs_list = [log for log in logs_list if source_filter.lower() in log['source'].lower()]
        
        # 返回最后N行
        return logs_list[-lines:] if len(logs_list) > lines else logs_list
    
    def clear_logs(self):
        """清空日志"""
        with self.lock:
            self.logs.clear()
    
    def get_stats(self) -> Dict:
        """获取日志统计信息"""
        with self.lock:
            total_logs = len(self.logs)
            
            # 统计各级别日志数量
            level_counts = {}
            source_counts = {}
            
            for log in self.logs:
                level = log['level']
                source = log['source']
                
                level_counts[level] = level_counts.get(level, 0) + 1
                source_counts[source] = source_counts.get(source, 0) + 1
            
            return {
                "total_logs": total_logs,
                "level_counts": level_counts,
                "source_counts": source_counts,
                "max_capacity": self.max_logs,
                "log_file": self.log_file
            }


# 全局文件日志收集器实例
_file_collector = None
_file_collector_lock = threading.Lock()


def get_file_log_collector() -> FileLogCollector:
    """获取全局文件日志收集器实例"""
    global _file_collector
    
    if _file_collector is None:
        with _file_collector_lock:
            if _file_collector is None:
                _file_collector = FileLogCollector(max_logs=2000)
    
    return _file_collector


def setup_file_logging():
    """设置文件日志系统"""
    collector = get_file_log_collector()
    return collector


if __name__ == "__main__":
    # 测试文件日志收集器
    collector = setup_file_logging()
    
    # 生成一些测试日志
    from loguru import logger
    
    logger.info("文件日志收集器测试开始")
    logger.debug("这是调试信息")
    logger.warning("这是警告信息")
    logger.error("这是错误信息")
    logger.info("文件日志收集器测试结束")
    
    # 等待文件写入和监控
    time.sleep(2)
    
    # 获取日志
    logs = collector.get_logs(10)
    print(f"收集到 {len(logs)} 条日志:")
    for log in logs:
        print(f"  [{log['level']}] {log['source']}: {log['message']}")
    
    # 获取统计信息
    stats = collector.get_stats()
    print(f"\n统计信息: {stats}")
