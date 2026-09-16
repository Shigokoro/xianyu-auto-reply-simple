"""services/send_message_preflight.py —— 对外发消息 API 的前置校验（方案 C3 第五刀·第 6 段）。

/send-message（128 行）是**对外 API**（秘钥鉴权，第三方可直接调用），它的校验文案与判定顺序
就是对外契约。里面有两段纯逻辑此前埋在路由里、一行测试都没有：

  ① clean_param：参数清洗 —— 先删**字面**的「反斜杠+n」两字符，再删真换行。
     顺序在绝大多数输入上无差别（两个模式互不产生对方），只有「反斜杠 + 真换行 + n」
     这种**拼接后恰好成形**的输入才暴露区别：先删真换行会当场造出一个「反斜杠+n」并被
     第二步吃掉，而原顺序会把它留下来。原实现就是这个顺序，照抄不改。五个参数都用它，
     失败日志路径上也用它（那里还依赖 locals() 守卫）。
  ② 必填参数的**判定顺序**：cookie_id -> chat_id -> to_user_id -> message，
     第一个为空的决定返回哪句错误 —— 顺序变了，调用方看到的提示就变了。

★ 顺带把「测试秘钥」这个后门显式化：clean_api_key == zhinina_test_key 时直接返回成功，
  不查库。它此前只是一个散落在路由里的字面量，抽取后可被测试钉住（也提醒维护者它的存在）。
"""
from typing import Any, Mapping, Optional, Tuple

TEST_API_KEY = "zhinina_test_key"

MSG_API_KEY_EMPTY = "API秘钥不能为空"
MSG_API_KEY_INVALID = "API秘钥验证失败"
MSG_API_KEY_OK = "接口验证成功"
MSG_PARAM_EMPTY_TPL = "参数 %s 不能为空"

# ★ 顺序即契约：第一个为空的参数决定返回哪条提示
REQUIRED_PARAMS: Tuple[str, ...] = ("cookie_id", "chat_id", "to_user_id", "message")


def clean_param(value: Any) -> Any:
    """清理参数中的换行符（非字符串原样返回）。

    ★ 顺序与原实现一致：先 replace('\\n') 再 replace('\n')。
    """
    if isinstance(value, str):
        return value.replace("\\n", "").replace("\n", "")
    return value


def is_test_api_key(api_key: Any) -> bool:
    """是否为内置测试秘钥（后门：命中即直接返回成功，不查库）。"""
    return api_key == TEST_API_KEY


def first_missing_param(values: Mapping[str, Any]) -> Optional[str]:
    """按 REQUIRED_PARAMS 的顺序返回第一个空值参数名；全都有值则 None。"""
    for name in REQUIRED_PARAMS:
        if not values.get(name):
            return name
    return None


def missing_param_message(name: str) -> str:
    return MSG_PARAM_EMPTY_TPL % name
