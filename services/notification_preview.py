"""services/notification_preview.py —— 通知模板「测试发送」的纯部分（方案 C3 第五刀·第 3 段）。

★ 为什么叫 preview 而不是 test：.gitignore 第 97 行有 *\u005f_test.py（本意是不提交测试文件），
  模块名以 _test.py 结尾会被**静默忽略**、进不了 commit —— 这个坑当场抓到过一次。

/api/notification-templates/test（245 行）里其实有两段**纯逻辑**，其余是按渠道类型分支的 HTTP 发送（本就不纯，留在路由）：
  ① 57 行的 test_data 字面量（按模板类型给出占位符取值）；
  ② 把 {key} 占位符替换成测试值。

★ 顺带钉住一条此前没人守的不变量：**每个受支持的模板类型都必须有测试数据** ——
  否则占位符不会被替换，操作者会在飞书/Bark 里收到字面量 {account_id}。
  这条以前只能靠人肉比对两个列表。

★ 如实记录一个**本次未修改**的不一致（留给用户决策）：
  DB 的 notification_templates 有 **8** 种类型（多一个 account_paused，真实发送路径
  XianyuAutoAsync.send_account_paused_notification 正在用它），但
  SUPPORTED_NOTIFICATION_TEMPLATE_TYPES 只列了 **7** 种 —— 于是
  GET/PUT /notification-templates/account_paused 与带 account_paused 的测试发送都会被 400 拒绝。
  本模块的 test_data 里**原样保留**了 account_paused 条目，上层一旦放行即可直接用。
"""
import re
from typing import Any, Dict, Iterable, List, Mapping

TEST_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def build_test_data(now: str) -> Dict[str, Dict[str, Any]]:
    """按模板类型给出测试用占位符取值（原样搬自路由，逐字面一致）。

    now: 已格式化好的时间字符串（原代码用 time.strftime(TEST_TIME_FORMAT)）。
    """
    return {
        "message": {
            "account_id": "测试账号",
            "buyer_name": "测试买家",
            "buyer_id": "123456789",
            "item_id": "987654321",
            "chat_id": "test_chat_001",
            "message": "这是一条测试消息",
            "time": now,
        },
        "token_refresh": {
            "account_id": "测试账号",
            "time": now,
            "error_message": "这是一条测试异常信息",
            "verification_url": "https://example.com/verify",
        },
        "delivery": {
            "account_id": "测试账号",
            "buyer_name": "测试买家",
            "buyer_id": "234567890",
            "item_id": "876543210",
            "chat_id": "test_chat_002",
            "result": "测试发货成功",
            "time": now,
        },
        "slider_success": {
            "account_id": "测试账号",
            "time": now,
            "status_text": "cookies已自动更新到数据库",
        },
        "face_verify": {
            "account_id": "测试账号",
            "time": now,
            "verification_action": "请点击验证链接完成验证:",
            "verification_url": "https://passport.goofish.com/mini_login.htm?example=test",
            "verification_type": "身份验证",
        },
        "password_login_success": {
            "account_id": "测试账号",
            "time": now,
            "cookie_count": "30",
        },
        "cookie_refresh_success": {
            "account_id": "测试账号",
            "time": now,
            "cookie_count": "30",
        },
        # ★ 下面这条不在 SUPPORTED_NOTIFICATION_TEMPLATE_TYPES 里（见模块头说明），
        #   但真实发送路径在用，故原样保留。
        "account_paused": {
            "account_id": "测试账号",
            "status_note": "待二维码验证",
            "pause_reason": "二维码验证",
            "time": now,
            "error_message": "检测到需要人工完成的二维码验证",
            "verification_url": "https://passport.goofish.com/mini_login.htm?example=test",
            "action_hint": "请先完成验证，再恢复账号运行。",
        },
    }


def render_template(template: str, template_type: str,
                    test_data: Mapping[str, Mapping[str, Any]]) -> str:
    """把 {key} 占位符替换成测试值（原代码的 for + str.replace 逐字面一致）。"""
    rendered = template
    for key, value in (test_data.get(template_type) or {}).items():
        rendered = rendered.replace("{%s}" % key, str(value))
    return rendered


def missing_test_data_types(supported: Iterable[str],
                            test_data: Mapping[str, Any]) -> List[str]:
    """受支持但**没有**测试数据的模板类型（应为空；否则占位符不会被替换）。"""
    return sorted(t for t in supported if t not in test_data)


def leftover_placeholders(text: str) -> List[str]:
    """渲染后仍残留的占位符（如 {account_id}）—— 用于回归断言。"""
    return sorted(set(_PLACEHOLDER_RE.findall(text or "")))
