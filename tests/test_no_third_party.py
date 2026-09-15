# -*- coding: utf-8 -*-
"""L4 铁律回归：不得再引入不受信任的第三方介入。

背景（用户 2026-09-16 明确）：
    "当前目的是排除不受信任的第三方介入"
    卡券只需要本地创建（text/data/image），不要远端发卡实现；
    商品详情只从闲鱼获取；通知/查询等不得指向作者或来路不明的服务器。

本用例是**静态源码守卫**：扫描仓库源码（排除文档/数据/日志/本地库/测试自身），
一旦有人把作者服务器、第三方发卡平台、第三方占位图/CDN 加回来，这里立刻红。

允许保留的出站目标（白名单）：
  · 闲鱼/淘宝平台自身：goofish.com / taobao.com / alicdn.com / mmstat.com
  · 用户自己填的 AI / 通知渠道默认地址：dashscope、googleapis、day.app、telegram.org、
    qyapi.weixin.qq.com、open.feishu.cn、oapi.dingtalk.com
  · 占位示例：example.com / your-domain.com / your-server.com / localhost / 127.0.0.1
"""
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKIP_DIRS = {
    '.git', 'docs', 'data', 'logs', 'browser_data', 'update_backup', 'node_modules',
    'tests', '__pycache__', 'static/uploads', 'static/lib', '.venv', 'venv',
    'tools',  # 开发/运维脚本（含一次性清理脚本），不进容器运行路径
}
SCAN_EXT = {'.py', '.js', '.html', '.css', '.yml', '.yaml', '.json', '.sh'}

# 绝不能出现的字符串（作者服务器 / 第三方发卡 / 第三方占位图 / 外部 CDN）
FORBIDDEN = [
    '116.196.116.76',
    'price.78shuk.top',
    '36.111.68.231',
    'selfapi.zhinianboke.com',
    'api.ipify.org',          # 出网 IP 探测默认必须关闭（要开只能靠环境变量）
    'via.placeholder.com',
    'cdn.jsdelivr.net',
    'yifan_api',              # 远端发卡类型（已删）
    'yifan.php',
    '_send_qq_notification',  # 硬编码第三方 QQ 机器人服务器
]

# 例外：DB 的 CHECK 约束保留 'yifan_api'（历史库兼容，不再产生该类型；改约束要动库，收益为零）
ALLOW_IN = {
    'yifan_api': {'db_manager.py'},
}


def iter_source_files():
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(root, REPO).replace('\\', '/')
        if any(rel == s or rel.startswith(s + '/') for s in SKIP_DIRS):
            continue
        for name in files:
            if os.path.splitext(name)[1].lower() in SCAN_EXT:
                yield os.path.join(root, name)


class TestNoUntrustedThirdParty(unittest.TestCase):
    def test_forbidden_markers_absent(self):
        hits = []
        for path in iter_source_files():
            try:
                with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                    text = f.read()
            except OSError:
                continue
            for bad in FORBIDDEN:
                if bad in text:
                    rel = os.path.relpath(path, REPO).replace('\\', '/')
                    if rel in ALLOW_IN.get(bad, set()):
                        continue
                    hits.append('%s -> %s' % (rel, bad))
        self.assertEqual([], hits, '发现不受信任的第三方残留：\n' + '\n'.join(hits))

    def test_card_types_are_local_only(self):
        """卡券类型下拉只允许 请选择 / text / data / image。"""
        with open(os.path.join(REPO, 'static', 'index.html'), 'r', encoding='utf-8', errors='ignore') as f:
            html = f.read()
        allowed = {'', 'text', 'data', 'image'}
        import re
        for m in re.finditer(r'<select[^>]*id="(?:edit)?[cC]ardType"[^>]*>(.*?)</select>', html, re.S):
            values = set(re.findall(r'<option value="([^"]*)"', m.group(1)))
            self.assertTrue(values <= allowed,
                            '卡券类型里出现了非本地类型: %s' % sorted(values - allowed))

    def test_chart_js_is_local(self):
        with open(os.path.join(REPO, 'static', 'index.html'), 'r', encoding='utf-8', errors='ignore') as f:
            html = f.read()
        self.assertIn('/static/lib/chart.js/chart.min.js', html)
        self.assertTrue(os.path.exists(os.path.join(REPO, 'static', 'lib', 'chart.js', 'chart.min.js')),
                        'chart.js 本地文件缺失')

    def test_item_detail_fetch_is_browser_only(self):
        """商品详情只能走闲鱼浏览器链路，不得再调用外部 API。"""
        with open(os.path.join(REPO, 'XianyuAutoAsync.py'), 'r', encoding='utf-8', errors='ignore') as f:
            src = f.read()
        self.assertIn('_fetch_item_detail_from_browser', src)
        self.assertNotIn('zhinianboke', src)
        self.assertNotIn("get('api_url')", src)


if __name__ == '__main__':
    unittest.main()
