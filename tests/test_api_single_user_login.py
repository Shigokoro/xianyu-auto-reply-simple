"""S1-P5b（D4）：多用户登录入口整体移除 回归测试。

D4（用户决策）：只保留单用户（管理员）登录 —— 移除注册、邮箱/密码登录、邮箱/验证码登录。

| 层 | 移除内容 |
|---|---|
| 后端 | POST /register、POST /send-verification-code、GET /register.html、PUT /registration-settings + 3 个请求模型 |
| 页面 | static/register.html 整页 |
| 登录页 | 「邮箱/密码」「邮箱/验证码」两个 tab 与两个表单块、「立即注册」区块、sendVerificationCode() |
| 设置页 | 「开启用户注册」开关（index.html）+ 加载/保存逻辑（app.js） |

保留：
* users 表 —— 管理员账号就在里面（登录本身依赖它）；
* 登录图形验证码（captcha_codes）—— 那是**单用户**登录验证码，不属于多用户登录能力；
* GET /registration-status 保留但**固定返回 enabled=false**：登录页 JS 仍在调用它，
  删掉会让登录页报错。

★ 两条方法论约束（都是踩过的坑）：
  1) 断言"某路由/字符串已消失"时**必须先去注释/文档字符串** —— 否则解释性注释里
     提到旧路径就会让测试假失败（C-08 / F10 / F9 都踩过）；
  2) assertNotIn 失败时 unittest 会把整个 haystack 打出来（15k 行的文件是一场灾难），
     所以这里只对"路由清单"这类小集合做集合断言。
"""
import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def strip_hash_comments(src: str) -> str:
    """去掉 Python 的 # 注释（字符串里的 # 会一并去掉，对本文件的断言无影响）。"""
    return re.sub(r"#[^\n]*", "", src)


def strip_docstrings(src: str) -> str:
    """把 docstring 所在行清空，保持行号与其余内容不变。

    ★ 必须**先**在原始源码上 ast.parse（源码合法），再在结果上去 # 注释。
      反过来做会踩坑：行的 # 可能落在字符串里，去掉后字符串没闭合，
      ast.parse 直接 SyntaxError（本文件第一版就踩了）。
    """
    out = src
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", None) or []
        if not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
                and first.value.lineno == first.value.end_lineno):
            lines = out.split("\n")
            raw = lines[first.value.lineno - 1].strip()
            if raw.startswith('"""') or raw.startswith("'''"):
                lines[first.value.lineno - 1] = ""
                out = "\n".join(lines)
    return out


def python_code_only(path: str) -> str:
    return strip_hash_comments(strip_docstrings(read(path)))


def html_without_comments(src: str) -> str:
    return re.sub(r"<!--.*?-->", "", src, flags=re.S)


def js_without_comments(src: str) -> str:
    # 不碰 http:// 这类协议前缀
    return re.sub(r"(?<!:)//[^\n]*", "", src)


ROUTE_RE = re.compile(r"^@app\.(?:get|post|put|delete)\(\s*['\"]([^'\"]+)", re.M)
CODE_SYMBOLS = (
    "\nasync def register(",
    "\ndef register_page(",
    "\nasync def send_verification_code(",
    "\ndef update_registration_settings(",
    "\nclass RegisterRequest(",
    "\nclass SendCodeRequest(",
    "\nclass RegistrationSettingUpdate(",
)
GONE_FROM_LOGIN = (
    "邮箱/密码",
    "邮箱/验证码",
    "立即注册",
    "register.html",
    "send-verification-code",
    "sendVerificationCode",
)
KEPT_IN_LOGIN = (
    'id="username"',
    'id="password"',
    'id="loginForm"',
    'id="securityCaptchaSection"',
    "checkLoginCaptchaEnabled",
    "loginForm.addEventListener('submit'",
    "/login",
)
JS_CONTRACT_NODES = (
    'name="loginType" id="usernameLogin" value="username" checked',
    'id="emailPasswordLoginForm"',
    'id="emailCodeLoginForm"',
    'id="registerSection"',
)
GONE_FROM_SETTINGS = ("registrationEnabled", "registration-settings", "loadRegistrationSettings")
GONE_FROM_INDEX = ("开启用户注册", "关闭后，新用户将无法注册账号", "登录与注册设置")


class TestSingleUserLoginContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        server_path = os.path.join(ROOT, "reply_server.py")
        cls.server_code = python_code_only(server_path)
        cls.routes = set(ROUTE_RE.findall(cls.server_code))
        cls.login = read(os.path.join(ROOT, "static", "login.html"))
        cls.login_code = html_without_comments(cls.login)
        cls.index = read(os.path.join(ROOT, "static", "index.html"))
        # ★ 断言"文案已消失"必须去 HTML 注释：解释性注释里提到被删的旧文案
        #   会让断言假失败（本文件第一版就踩了 —— 注释里写了「开启用户注册」）
        cls.index_code = html_without_comments(cls.index)
        cls.appjs = js_without_comments(read(os.path.join(ROOT, "static", "js", "app.js")))

    def test_removed_routes_are_gone(self):
        for path in ("/register", "/register.html", "/send-verification-code",
                     "/registration-settings"):
            self.assertNotIn(path, self.routes, "路由应当已删除: " + path)

    def test_removed_handlers_and_models_are_gone(self):
        for gone in CODE_SYMBOLS:
            self.assertFalse(gone in self.server_code, "符号应当已删除: " + gone.strip())

    def test_registration_status_is_pinned_off(self):
        """保留的兼容接口必须恒为关闭，且不再读 system_settings。"""
        idx = self.server_code.find("def get_registration_status")
        self.assertGreater(idx, 0, "兼容接口不应被删掉（登录页 JS 仍在调用）")
        body = self.server_code[idx:idx + 1500]
        self.assertIn("'enabled': False", body, "应当固定返回关闭")
        self.assertFalse("registration_enabled" in body, "不应再读注册开关设置")

    def test_registration_page_file_is_deleted(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "static", "register.html")))

    def test_login_page_has_no_multi_user_entries(self):
        for gone in GONE_FROM_LOGIN:
            self.assertFalse(gone in self.login_code, "登录页不应再出现: " + gone)

    def test_login_page_keeps_the_single_user_flow(self):
        """删入口不能删能力：用户名/密码 + 安全验证码 + 提交处理必须原样在。"""
        for kept in KEPT_IN_LOGIN:
            self.assertTrue(kept in self.login, "登录能力被误删: " + kept)

    def test_login_page_keeps_js_contract_nodes(self):
        """隐藏的 username 单选与两个同名空容器是既有 JS 的契约节点。"""
        for kept in JS_CONTRACT_NODES:
            self.assertTrue(kept in self.login, "JS 契约节点被误删: " + kept)

    def test_login_page_div_balance(self):
        self.assertEqual(self.login.count("<div"), self.login.count("</div>"),
                         "登录页 <div>/</div> 必须平衡")

    def test_settings_ui_has_no_registration_switch(self):
        for gone in GONE_FROM_SETTINGS:
            self.assertFalse(gone in self.index_code, "设置页不应再出现: " + gone)
            self.assertFalse(gone in self.appjs, "app.js 不应再出现: " + gone)
        # 卡片标题/说明文字也要跟着改：UI 上不能还写着"登录与注册设置"
        for gone in GONE_FROM_INDEX:
            self.assertFalse(gone in self.index_code, "设置页文案不应再出现: " + gone)


if __name__ == "__main__":
    unittest.main(verbosity=2)
