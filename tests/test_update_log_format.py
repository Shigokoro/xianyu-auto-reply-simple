# -*- coding: utf-8 -*-
"""更新日志格式守卫：一行一个条目（按面板解析器的语义）。

为什么会有这条用例
------------------
a02a52f 想补第 8 条，却把它拼到了第 7 条的**同一物理行**上 —— 面板里 v1.2.0
只显示 7 条，第 7 条正文里还混着 "','🔧8.…" 这种 Python 列表标点。
数据层看不出错，UI 层就是丢条目 + 乱文（三方复审里两位成员各自用前端真解析器复现）。

面板用 static/js/app.js 的 parseLocalUpdateLog 逐行解析：
  1) 按 \r?\n 切行；
  2) normalizeUpdateLogLine 剥掉行首的 ' 与行尾的 ', / ；
  3) 用 /^(\D*?)(\d+)\.\s*(.+)$/ 取编号条目 —— **一行最多一个条目**。
本用例用 Python 复刻这两步，因此"两行被合并"必然变红。
"""
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(ROOT, 'static', 'update_log.txt')

NUMBERED_RE = re.compile(r'^(\D*?)(\d+)\.\s*(.+)$')
RELEASE_RE = re.compile(
    r'^发布\s+(v\d+(?:\.\d+)+)(?:[（(](\d{4}-\d{2}-\d{2})[）)])?[：:]\s*(.*)$'
)


def read_log():
    with io.open(LOG_PATH, 'r', encoding='utf-8') as fh:
        return fh.read()


def normalize(raw):
    """与 app.js:19554-19561 同语义。"""
    text = raw.strip()
    if text.startswith("'"):
        text = text[1:]
    text = re.sub(r"',?\s*$", '', text)
    text = re.sub(r'；\s*$', '', text)
    return text.strip()


def parse(content):
    """与 app.js:19572-19609 同语义，返回 [{version, items:[(num, text)]}]。"""
    releases = []
    current = None
    for raw in content.split('\n'):
        line = normalize(raw)
        matched = NUMBERED_RE.match(line)
        if not matched:
            continue
        number = int(matched.group(2))
        text = matched.group(3)
        release_matched = RELEASE_RE.match(text)
        if release_matched:
            current = {'version': release_matched.group(1), 'items': []}
            releases.append(current)
            text = release_matched.group(3)
        elif number == 1:
            # 与 app.js 一致：后续旧日志缺版本标题，停止解析
            break
        if current is None or not text:
            continue
        current['items'].append((number, text))
    return releases


def find_merged_lines(content):
    """返回"一行里塞了多个条目"的行号 —— 判据是出现 Python 列表分隔符 ','。"""
    merged = []
    for idx, raw in enumerate(content.split('\n'), 1):
        if "','" in raw:
            merged.append(idx)
    return merged


class TestUpdateLogFormat(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.content = read_log()
        cls.releases = parse(cls.content)

    def test_no_merged_lines(self):
        self.assertEqual(
            find_merged_lines(self.content), [],
            '★ 有行把两个条目拼在了一起（app.js 每行只解析一个条目，第二个会被丢掉）')

    def test_merged_line_detector_positive_control(self):
        """阳性对照：判据必须能抓到 a02a52f 那次的形态。"""
        sample = "'🔧7.修复 Cookie 刷新；','🔧8.全链路审计修复；',\n"
        self.assertEqual(find_merged_lines(sample), [1],
                         '★ 阳性对照失败：判据抓不到"两个条目同一行"')

    def test_every_release_numbering_is_contiguous(self):
        self.assertTrue(self.releases, '至少要解析出一个版本块')
        for release in self.releases:
            numbers = [num for num, _ in release['items']]
            self.assertEqual(
                numbers, list(range(1, len(numbers) + 1)),
                '★ %s 块的条目编号不连续: %s（面板会显示错乱或丢条目）'
                % (release['version'], numbers))

    def test_v120_block_keeps_eight_entries(self):
        """a02a52f 的目标就是"第 8 条"—— 它必须真的成为一条。"""
        block = next((r for r in self.releases if r['version'] == 'v1.2.0'), None)
        self.assertIsNotNone(block, '更新日志里应当有 v1.2.0 块')
        self.assertGreaterEqual(
            len(block['items']), 8,
            '★ v1.2.0 块只剩 %d 条 —— 第 8 条又被合并/删掉了' % len(block['items']))

    def test_item_text_has_no_list_punctuation(self):
        for release in self.releases:
            for number, text in release['items']:
                self.assertNotIn("','", text,
                                 '★ %s 第 %d 条正文里混入了列表标点' % (release['version'], number))
                self.assertFalse(text.lstrip().startswith("'"),
                                 '★ %s 第 %d 条正文以引号开头' % (release['version'], number))


if __name__ == '__main__':
    unittest.main(verbosity=2)
