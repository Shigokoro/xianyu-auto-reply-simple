"""
自动确认发货模块 - 解密版本
这是secure_confirm_ultra.py的解密版本，用于自动确认发货功能
"""

import asyncio
import json
import time
import aiohttp
from loguru import logger
from kernel.xianyu_utils import generate_sign, trans_cookies
from utils.browser_identity import resolve_user_agent


# ★ 2026-11-28：平台明确回答「订单/物流单不存在」等终态错误时，重试永远不会成功。
#   这里是标记清单的唯一真源：auto_confirm 用它提前返回真实原因，
#   XianyuAutoAsync._is_non_retryable_platform_confirm_error 复用同一份清单。
#   生产实证：订单 3316591779044163496 每轮都收到 B01::物流订单不存在，
#   旧代码在本函数里重试 4 次，最后把真实原因替换成「重试次数过多」返回，
#   调用方无法判定终态 ⇒ 30 分钟一轮无限补确认。
NON_RETRYABLE_CONFIRM_MARKERS = (
    'ORDER_STATUS_ERROR',
    '订单状态不正确',
    'B01::物流订单不存在',
    '物流订单不存在',
)


class SecureConfirm:
    """自动确认发货类"""

    def __init__(self, session, cookies_str, cookie_id, main_instance=None):
        """
        初始化确认发货实例

        Args:
            session: aiohttp会话对象
            cookies_str: Cookie字符串
            cookie_id: Cookie ID
            main_instance: 主实例对象（XianyuLive）
        """
        self.session = session
        self.cookies_str = cookies_str
        self.cookie_id = cookie_id
        self.main_instance = main_instance

        # 解析cookies
        self.cookies = trans_cookies(cookies_str) if cookies_str else {}

        # Token相关属性
        self.current_token = None
        self.last_token_refresh_time = 0
        self.token_refresh_interval = 3600  # 1小时

    def _serialize_cookies(self, cookies_dict=None):
        cookies = cookies_dict or self.cookies
        return '; '.join([f"{k}={v}" for k, v in cookies.items() if k])

    def _sync_session_cookie_header(self):
        """把新 cookie 写回 aiohttp session 头（F-4：本类此前**漏了这一步**）。

        主实例的 _set_runtime_cookie_state 一直有它；这里没有，靠调用方
        （XianyuAutoAsync.auto_confirm 之后的回灌）隐式补齐 —— 一旦调用点变化，
        session 就会继续用旧 cookie 发请求，而且没有任何日志。
        """
        if self.session and not self.session.closed:
            self.session.headers['cookie'] = self.cookies_str

    def _set_runtime_cookie_state(self, cookies_dict=None, cookies_str=None):
        # ★ F-4：规整/序列化统一走 services/cookie_state（与另外 3 份实现同源）
        from services.cookie_state import parse_and_normalize

        normalized_cookies, new_cookie_string = parse_and_normalize(
            cookies_dict=cookies_dict, cookies_str=cookies_str
        )
        if not normalized_cookies:
            return False

        previous_cookie_string = self.cookies_str
        self.cookies = normalized_cookies
        self.cookies_str = new_cookie_string
        self._sync_session_cookie_header()
        return self.cookies_str != previous_cookie_string

    def _extract_set_cookie_updates(self, response_headers):
        if not response_headers:
            return {}

        set_cookie_values = []
        try:
            if hasattr(response_headers, 'getall') and 'set-cookie' in response_headers:
                set_cookie_values = response_headers.getall('set-cookie', [])
            elif hasattr(response_headers, 'get_all'):
                set_cookie_values = response_headers.get_all('set-cookie', [])
            elif isinstance(response_headers, dict):
                raw_value = response_headers.get('set-cookie') or response_headers.get('Set-Cookie')
                if isinstance(raw_value, list):
                    set_cookie_values = raw_value
                elif raw_value:
                    set_cookie_values = [raw_value]
        except Exception:
            set_cookie_values = []

        updates = {}
        for cookie in set_cookie_values:
            if '=' not in cookie:
                continue
            name, value = cookie.split(';')[0].split('=', 1)
            updates[name.strip()] = value.strip()
        return updates

    async def _apply_response_cookie_updates(self, response_headers):
        updates = self._extract_set_cookie_updates(response_headers)
        if not updates:
            return False

        merged_cookies = dict(self.cookies)
        merged_cookies.update(updates)
        changed = self._set_runtime_cookie_state(cookies_dict=merged_cookies)
        if changed:
            await self._update_config_cookies()
        return changed

    def _safe_str(self, obj):
        """安全字符串转换"""
        try:
            return str(obj)
        except:
            return "无法转换的对象"


    async def _update_config_cookies(self):
        """更新数据库中的Cookie配置"""
        try:
            from db_manager import db_manager
            # 更新数据库中的cookies
            db_manager.update_cookie_account_info(self.cookie_id, cookie_value=self.cookies_str)
            logger.debug(f"【{self.cookie_id}】已更新数据库中的Cookie")
        except Exception as e:
            logger.error(f"【{self.cookie_id}】更新数据库Cookie失败: {self._safe_str(e)}")


    async def auto_confirm(self, order_id, item_id=None, retry_count=0):
        """自动确认发货 - 使用真实商品ID刷新token"""
        if retry_count >= 4:  # 最多重试3次
            logger.error("自动确认发货失败，重试次数过多")
            return {"error": "自动确认发货失败，重试次数过多"}

        # 保存item_id供Token刷新使用
        if item_id:
            self._current_item_id = item_id
            logger.debug(f"【{self.cookie_id}】设置当前商品ID: {item_id}")

        params = {
            'jsv': '2.7.2',
            'appKey': '34839810',
            't': str(int(time.time()) * 1000),
            'sign': '',
            'v': '1.0',
            'type': 'originaljson',
            'accountSite': 'xianyu',
            'dataType': 'json',
            'timeout': '20000',
            'api': 'mtop.taobao.idle.logistic.consign.dummy',
            'sessionOption': 'AutoLoginOnly',
        }

        data_val = '{"orderId":"' + order_id + '", "tradeText":"","picList":[],"newUnconsign":true}'
        data = {
            'data': data_val,
        }

        # 始终从最新的cookies中获取_m_h5_tk token（刷新后cookies会被更新）
        token = trans_cookies(self.cookies_str).get('_m_h5_tk', '').split('_')[0] if trans_cookies(self.cookies_str).get('_m_h5_tk') else ''

        if token:
            logger.info(f"使用cookies中的_m_h5_tk token: {token}")
        else:
            logger.warning("cookies中没有找到_m_h5_tk token")

        sign = generate_sign(params['t'], token, data_val)
        params['sign'] = sign

        try:
            logger.info(f"【{self.cookie_id}】开始自动确认发货，订单ID: {order_id}")

            # 设置请求超时
            request_timeout = aiohttp.ClientTimeout(total=30)
            # 避免跨事件循环复用session导致的timeout上下文错误；每次请求使用当前协程内的新session
            request_headers = {
                'cookie': self.cookies_str,
                # ★ 2026-10-02：UA 统一走唯一真源（原先写死 Chrome/138）
                'user-agent': resolve_user_agent(),
                'accept': 'application/json',
                'content-type': 'application/x-www-form-urlencoded'
            }

            # 如主实例配置了HTTP代理，沿用代理
            proxy_url = None
            try:
                if self.main_instance is not None:
                    proxy_url = getattr(self.main_instance, '_http_proxy_url', None)
            except Exception:
                proxy_url = None

            async with aiohttp.ClientSession(headers=request_headers, timeout=request_timeout) as session:
                async with session.post(
                    'https://h5api.m.goofish.com/h5/mtop.taobao.idle.logistic.consign.dummy/1.0/',
                    params=params,
                    data=data,
                    proxy=proxy_url
                ) as response:
                    res_json = await response.json()

                    if await self._apply_response_cookie_updates(response.headers):
                        logger.debug("已更新Cookie到数据库")

                    logger.info(f"【{self.cookie_id}】自动确认发货响应: {res_json}")

                    # 检查响应结果
                    if res_json.get('ret') and res_json['ret'][0] == 'SUCCESS::调用成功':
                        logger.info(f"【{self.cookie_id}】✅ 自动确认发货成功，订单ID: {order_id}")
                        return {"success": True, "order_id": order_id}
                    else:
                        error_msg = res_json.get('ret', ['未知错误'])[0] if res_json.get('ret') else '未知错误'
                        logger.warning(f"【{self.cookie_id}】❌ 自动确认发货失败: {error_msg}")

                        # 平台已经发货成功（幂等场景）：视为确认成功，不要报错重试。
                        # 典型返回：ORDER_ALREADY_DELIVERY::已发货成功，请刷新页面~
                        already_delivered_markers = (
                            'ORDER_ALREADY_DELIVERY',
                            '已发货成功',
                            'ALREADY_DELIVERY',
                        )
                        if any(marker in error_msg for marker in already_delivered_markers):
                            logger.warning(
                                f"【{self.cookie_id}】平台返回订单已发货（幂等确认），按确认成功处理: {error_msg}"
                            )
                            return {
                                "success": True,
                                "order_id": order_id,
                                "already_delivered": True,
                                "message": error_msg,
                            }

                        if 'FAIL_SYS_SESSION_EXPIRED' in error_msg or 'Session过期' in error_msg:
                            return {
                                "error": error_msg,
                                "order_id": order_id,
                                "session_expired": True,
                                "need_relogin": True,
                                "confirm_retry_required": True,
                            }

                        # ★ 2026-11-28：终态错误就地返回，让调用方看到真实原因；
                        #   不能只重试到耗尽再回「重试次数过多」（会丢掉 B01 这类终态证据）。
                        if any(marker in error_msg for marker in NON_RETRYABLE_CONFIRM_MARKERS):
                            return {
                                "error": error_msg,
                                "order_id": order_id,
                                "order_status_error": True,
                                "non_retryable": True,
                                "stop_confirm_retry": True,
                                "confirm_retry_required": False,
                            }

                        return await self.auto_confirm(order_id, item_id, retry_count + 1)


        except Exception as e:
            logger.error(f"【{self.cookie_id}】自动确认发货API请求异常: {self._safe_str(e)}")
            await asyncio.sleep(0.5)

            # 网络异常也进行重试
            if retry_count < 2:
                logger.info(f"【{self.cookie_id}】网络异常，准备重试...")
                return await self.auto_confirm(order_id, item_id, retry_count + 1)

            return {"error": f"网络异常: {self._safe_str(e)}", "order_id": order_id}
