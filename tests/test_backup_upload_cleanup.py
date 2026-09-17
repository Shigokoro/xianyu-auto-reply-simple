# -*- coding: utf-8 -*-
"""结构守卫：POST /admin/backup/upload 的失败分支必须清理临时文件。

★ 2026-09-17 修的真实泄漏：「备份文件缺少必要的表」那条分支抛的是 HTTPException，
  而临时文件的清理只写在 except sqlite3.Error 里 —— HTTPException 直接 raise、绕过清理，
  于是 temp_backup_*.db 永久残留。
  又因为 temp_file_path 是**相对路径**，残留物落在进程 CWD（容器里就是 /app 这个代码目录 bind）。

为什么不放进上面验证 try 的 finally：那个文件在**成功路径**还要 shutil.move 去替换数据库，
只能针对「异常退出」清 —— 所以正确位置就是 except HTTPException 那一支。
"""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(PROJECT_ROOT, "reply_server.py")
ANCHOR = "上传数据库备份失败: {str(e)}"


class TestBackupUploadCleanup(unittest.TestCase):

    def test_http_exception_branch_removes_temp_file(self):
        with open(SERVER, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn(ANCHOR, src, "锚点不见了 —— 请重新核对 backup/upload 的错误分支")
        before = src[:src.index(ANCHOR)]
        seg = before[before.rindex("except HTTPException:"):]
        self.assertIn("os.remove(temp_file_path)", seg,
                      "HTTPException 分支必须清理 temp_backup_*.db，否则会永久残留在 CWD")

    def test_temp_file_is_still_moved_on_success(self):
        """阳性对照：成功路径仍然要把临时文件 move 成数据库 —— 别把清理改过头。"""
        with open(SERVER, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("shutil.move(temp_file_path, current_db_path)", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
