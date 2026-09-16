"""services/backup_upload.py —— 数据库备份上传的校验规则（方案 C3 第五刀·第 11 段）。

POST /admin/backup/upload（108 行）主体是「落盘 -> sqlite 校验 -> 备份现库 -> 换库 ->
重连 -> 验证失败回滚」的 IO 编排，但里面的**规则**原先散在三处 if 里、以字面量写死：

  1. 只收 .db           （原：backup_file.filename.endswith('.db')）
  2. 不超过 100MB       （原：len(content) > 100 * 1024 * 1024）
  3. 必须含最基本的两张表（原：required_tables = ['users', 'cookies']）

★ 只抽规则，四条 HTTPException 的**文案留在路由内**：门禁的 error_details 只认
  路由里内联的 detail= 字面量，没有委派机制 —— 文案搬走会被判「错误文案丢失」。
  规则/文案分离也正好对应各自的可变性：规则要靠用例钉住，文案要靠门禁钉住。

★ 本模块全部是纯判定，不碰文件系统也不碰 sqlite。
"""
from typing import Any, Dict, Iterable, List

BACKUP_EXTENSION = '.db'
MAX_BACKUP_BYTES = 100 * 1024 * 1024
# 最基本的表：缺任何一张都说明这个 .db 不是本系统的库
REQUIRED_TABLES = ('users', 'cookies')


def is_supported_backup_name(filename: Any) -> bool:
    """文件名是否以 .db 结尾。

    ★ 与原实现逐字面对齐：直接调 .endswith —— filename 为 None 时同样抛
      AttributeError，由路由兜底 except 转成 500。不改成 str(x or '') 那种
      「更健壮」的写法：那会把原本的 500 悄悄变成 400，是行为改变而不是健壮性提升。
    """
    return filename.endswith(BACKUP_EXTENSION)


def is_backup_too_large(size: int) -> bool:
    """大小是否超限（原实现是严格大于：恰好 100MB 放行）。"""
    return size > MAX_BACKUP_BYTES


def missing_required_tables(table_names: Iterable[Any]) -> List[str]:
    """返回缺失的必要表（保持 REQUIRED_TABLES 的顺序，用于拼错误文案）。

    ★ 与原实现一致：table_names 不可迭代时同样抛 TypeError（不写 table_names or ()
      —— 那会把「调用方传了 None」这种错误悄悄当成「一张表都没有」）。
    """
    present = set(table_names)
    return [table for table in REQUIRED_TABLES if table not in present]


def upload_ok(backup_file_path: Any, user_count: int) -> Dict[str, Any]:
    """恢复成功的信封（响应键由门禁按委派键放行）。"""
    return {
        'success': True,
        'message': '数据库恢复成功',
        'backup_file': backup_file_path,
        'user_count': user_count,
    }
