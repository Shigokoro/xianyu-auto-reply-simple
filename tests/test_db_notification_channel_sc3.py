# -*- coding: utf-8 -*-
"""B-1 回归：notification_channels.type 的 CHECK 约束必须接纳 serverchan3。

真实缺陷（第 46 轮在飞状态交接过来的阻塞点）：
    SC3 渠道前后端都接通后，保存仍返回 400 ——
    CHECK constraint failed: type IN ('qq','ding_talk',...,'telegram')
根因：SQLite 的 CHECK 约束里没有 serverchan3，而 SQLite **不能 ALTER 一个 CHECK**。
本项目既有做法是「重建表」（cards / notification_templates 都是这么做的）。

本文件把这条迁移路径钉死，并且刻意写成**双向断言**：

  * 旧约束下同一个 INSERT 必须失败 —— 证明测试不是恒真；
  * 迁移后必须成功，且历史数据原样保留 —— 特别是类型不能被
    `type_mapping.get(old_type, 'qq')` 这个兜底静默改写成 qq。

测试自带临时库（tempfile），不写应用库，因此不产生 TEST- 残留。
"""
import importlib.util
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_DEPS = importlib.util.find_spec("loguru") is not None

# 1.7 时代的真实形状（从测试容器 /app/data/xianyu_data.db 的 sqlite_master 抄下来）
OLD_CHECK_DDL = """
CREATE TABLE notification_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('qq','ding_talk','dingtalk','feishu','lark','bark','email','webhook','wechat','telegram')),
    config TEXT NOT NULL,
    enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

SC3_CONFIG = '{"sendkey":"sctp1Tk","uid":"1"}'


@unittest.skipUnless(HAS_DEPS, "需要容器环境（loguru）")
class TestServerchan3SchemaMigration(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="TEST-B1-SC3-")
        self.db_path = os.path.join(self.tmpdir, "sc3.db")
        self._managers = []

    def tearDown(self):
        for mgr in self._managers:
            try:
                mgr.conn.close()
            except Exception:
                pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _open(self):
        from db_manager import DBManager
        mgr = DBManager(db_path=self.db_path)
        self._managers.append(mgr)
        return mgr

    @staticmethod
    def _ddl(conn):
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='notification_channels'"
        ).fetchone()
        return row[0] if row else ""

    def _downgrade_to_v17_shape(self, mgr):
        """把表退回 1.7 形状，并保留历史数据。

        刻意照抄生产迁移的语序（建 _old → 拷贝 → DROP 原名 → RENAME），
        而不是 RENAME 原名 —— 后者会让 SQLite 把 message_notifications 的外键
        引用一并改写，污染本次断言所依赖的 schema。
        """
        conn = mgr.conn
        conn.execute("DROP TABLE IF EXISTS notification_channels_old")
        conn.execute(OLD_CHECK_DDL.replace(
            "CREATE TABLE notification_channels", "CREATE TABLE notification_channels_old"))
        conn.execute(
            "INSERT INTO notification_channels_old "
            "(id, name, user_id, type, config, enabled, created_at, updated_at) "
            "SELECT id, name, user_id, type, config, enabled, created_at, updated_at "
            "FROM notification_channels"
        )
        conn.execute("DROP TABLE notification_channels")
        conn.execute("ALTER TABLE notification_channels_old RENAME TO notification_channels")
        conn.execute(
            "INSERT INTO notification_channels (name, user_id, type, config) "
            "VALUES ('TEST-B1-LEGACY-QQ', 1, 'qq', '{}')"
        )
        conn.execute(
            "INSERT INTO notification_channels (name, user_id, type, config) "
            "VALUES ('TEST-B1-LEGACY-BARK', 1, 'bark', '{}')"
        )
        conn.execute("UPDATE system_settings SET value = '1.7' WHERE key = 'db_version'")
        conn.commit()

    # ---------------------------------------------------------------- 新库
    def test_01_fresh_db_accepts_serverchan3(self):
        mgr = self._open()
        self.assertIn("'serverchan3'", self._ddl(mgr.conn), "新库 CHECK 必须包含 serverchan3")
        channel_id = mgr.create_notification_channel(
            "TEST-B1-SC3", "serverchan3", SC3_CONFIG, user_id=1)
        self.assertTrue(channel_id)
        row = mgr.conn.execute(
            "SELECT type, config FROM notification_channels WHERE id = ?", (channel_id,)
        ).fetchone()
        self.assertEqual(row[0], "serverchan3")
        self.assertIn("sctp", row[1])

    # ------------------------------------------------- 旧库 → 迁移 → 可用
    def test_02_v17_db_migrates_and_keeps_legacy_rows(self):
        mgr = self._open()
        self._downgrade_to_v17_shape(mgr)
        self.assertNotIn("serverchan3", self._ddl(mgr.conn), "前置条件：已是 1.7 形状")

        # 反向断言：旧约束必须拒绝 —— 否则下面的"成功"毫无意义
        with self.assertRaises(sqlite3.IntegrityError):
            mgr.conn.execute(
                "INSERT INTO notification_channels (name, user_id, type, config) "
                "VALUES ('TEST-B1-REJECTED', 1, 'serverchan3', '{}')"
            )
        mgr.conn.rollback()
        mgr.conn.close()

        # 重新打开：init_db → check_and_upgrade_db 跑到 1.8 → 重建表
        mgr2 = self._open()
        self.assertIn("'serverchan3'", self._ddl(mgr2.conn), "迁移后 CHECK 必须包含 serverchan3")
        version = mgr2.conn.execute(
            "SELECT value FROM system_settings WHERE key = 'db_version'"
        ).fetchone()[0]
        self.assertEqual(version, "1.8")

        legacy = dict(mgr2.conn.execute(
            "SELECT name, type FROM notification_channels WHERE name LIKE 'TEST-B1-LEGACY-%'"
        ).fetchall())
        self.assertEqual(
            legacy, {"TEST-B1-LEGACY-QQ": "qq", "TEST-B1-LEGACY-BARK": "bark"},
            "重建不得改写历史类型（未知类型兜底成 qq 的规则不能吃掉已知类型）",
        )

        channel_id = mgr2.create_notification_channel(
            "TEST-B1-SC3", "serverchan3", SC3_CONFIG, user_id=1)
        self.assertTrue(channel_id, "迁移后必须能保存 serverchan3 渠道")

    # ------------------------------------------------------------ 幂等
    def test_03_rebuild_is_idempotent(self):
        mgr = self._open()
        before = self._ddl(mgr.conn)
        mgr.conn.execute(
            "INSERT INTO notification_channels (name, user_id, type, config) "
            "VALUES ('TEST-B1-IDEMPOTENT', 1, 'serverchan3', '{}')"
        )
        mgr.conn.commit()

        mgr.upgrade_notification_channels_types(mgr.conn.cursor())
        mgr.conn.commit()

        self.assertEqual(self._ddl(mgr.conn), before, "已含 serverchan3 时不应再重建")
        kept = mgr.conn.execute(
            "SELECT COUNT(*) FROM notification_channels WHERE name = 'TEST-B1-IDEMPOTENT'"
        ).fetchone()[0]
        self.assertEqual(kept, 1, "幂等守卫下数据必须原样保留")

    # ------------------------------------------------ P7 降险：生产形状（带数据）的迁移
    def test_04_rebuild_preserves_rows_and_bindings(self):
        """★ 生产库不是空表：渠道行 + 消息通知绑定在重建后都要原样可用。

        上一批只在空表上验过迁移（0 行），而 P7 要面对的是有真实数据的库 ——
        重建表会 DROP + RENAME，绑定关系（message_notifications.channel_id）与
        既有行都必须活下来，否则上线就会静默丢配置。
        """
        mgr = self._open()
        channel_id = mgr.create_notification_channel(
            "TEST-B1-KEEP", "bark", '{"device_key":"k"}', user_id=1)
        self.assertTrue(channel_id)
        self.assertTrue(mgr.set_message_notification("TEST-B1-COOKIE", channel_id, True))

        self._downgrade_to_v17_shape(mgr)          # 造出 1.7 形状（数据保留）
        bindings = mgr.conn.execute(
            "SELECT channel_id FROM message_notifications WHERE cookie_id = 'TEST-B1-COOKIE'"
        ).fetchall()
        self.assertEqual([r[0] for r in bindings], [channel_id], "前置条件：绑定指向该渠道")
        mgr.conn.close()

        mgr2 = self._open()                        # init_db → 1.8 → 重建
        self.assertIn("'serverchan3'", self._ddl(mgr2.conn))

        row = mgr2.conn.execute(
            "SELECT name, type, config FROM notification_channels WHERE id = ?", (channel_id,)
        ).fetchone()
        self.assertIsNotNone(row, "重建后原渠道行必须还在，且 id 不变")
        self.assertEqual(row[0], "TEST-B1-KEEP")
        self.assertEqual(row[1], "bark", "已知类型不得被兜底改写成 qq")
        self.assertIn("device_key", row[2], "config 必须原样保留")

        joined = mgr2.conn.execute(
            "SELECT nc.name FROM message_notifications mn "
            "JOIN notification_channels nc ON mn.channel_id = nc.id "
            "WHERE mn.cookie_id = 'TEST-B1-COOKIE'"
        ).fetchall()
        self.assertEqual([r[0] for r in joined], ["TEST-B1-KEEP"],
                         "★ 绑定必须仍能 JOIN 到同一个渠道（P7 上线前的关键不变量）")

    def test_05_rebuild_does_not_reuse_ids(self):
        """AUTOINCREMENT 序号必须跟着数据走：重建后新插入不得复用旧 id。

        复用 id 的后果不是"难看"而是**删错渠道**（前端按 id 删），所以这条要钉死。
        """
        mgr = self._open()
        first = mgr.create_notification_channel("TEST-B1-ID-A", "qq", "{}", user_id=1)
        self._downgrade_to_v17_shape(mgr)
        mgr.conn.close()

        mgr2 = self._open()
        second = mgr2.create_notification_channel(
            "TEST-B1-ID-B", "serverchan3", SC3_CONFIG, user_id=1)
        self.assertTrue(second)
        self.assertGreater(second, first, "重建后新插入的 id 必须大于既有最大 id")


if __name__ == "__main__":
    unittest.main(verbosity=2)
