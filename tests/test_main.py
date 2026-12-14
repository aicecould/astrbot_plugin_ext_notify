from __future__ import annotations

import asyncio
import json
import sys
import types
import unittest
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _install_astrbot_stubs() -> None:
    """Install lightweight AstrBot SDK stubs when astrbot is not installed locally."""
    if "astrbot.api.web" in sys.modules:
        return

    astrbot_mod = types.ModuleType("astrbot")
    api_mod = types.ModuleType("astrbot.api")
    agents_mod = types.ModuleType("astrbot.api.agents")
    event_mod = types.ModuleType("astrbot.api.event")
    star_mod = types.ModuleType("astrbot.api.star")
    web_mod = types.ModuleType("astrbot.api.web")

    class _DummyLogger:
        def info(self, *args, **kwargs):
            pass

        def warning(self, *args, **kwargs):
            pass

        def error(self, *args, **kwargs):
            pass

        def exception(self, *args, **kwargs):
            pass

    class AstrBotConfig(dict):
        pass

    @dataclass
    class TextPart:
        text: str

    @dataclass
    class UserMessageSegment:
        content: Any
        role: str = "user"

    @dataclass
    class AssistantMessageSegment:
        content: Any
        role: str = "assistant"

    class MessageChain:
        def __init__(self) -> None:
            self.chain: list[str] = []

        def message(self, text: str) -> MessageChain:
            self.chain.append(text)
            return self

    class Context:
        pass

    class Star:
        def __init__(self, context: Any, config: dict | None = None) -> None:
            self.context = context

    class _FakeResponse:
        def __init__(self, body: Any, status_code: int = 200) -> None:
            self.body = body
            self.status_code = status_code

    class _FakeRequestProxy:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {}
            self._json_body: Any = None

        async def json(self, default: Any = None) -> Any:
            return default if self._json_body is None else self._json_body

    fake_request = _FakeRequestProxy()

    def json_response(data: Any = None, *, status_code: int = 200, headers=None):
        return _FakeResponse({} if data is None else data, status_code=status_code)

    def error_response(
        message: str, *, status_code: int = 400, data: Any = None, headers=None
    ):
        return _FakeResponse(
            {"status": "error", "message": message, "data": data},
            status_code=status_code,
        )

    api_mod.AstrBotConfig = AstrBotConfig
    api_mod.logger = _DummyLogger()
    agents_mod.TextPart = TextPart
    agents_mod.UserMessageSegment = UserMessageSegment
    agents_mod.AssistantMessageSegment = AssistantMessageSegment
    event_mod.MessageChain = MessageChain
    star_mod.Context = Context
    star_mod.Star = Star
    web_mod.request = fake_request
    web_mod.json_response = json_response
    web_mod.error_response = error_response

    sys.modules["astrbot"] = astrbot_mod
    sys.modules["astrbot.api"] = api_mod
    sys.modules["astrbot.api.agents"] = agents_mod
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.star"] = star_mod
    sys.modules["astrbot.api.web"] = web_mod


_install_astrbot_stubs()

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main as plugin_module  # noqa: E402
from astrbot.api import web as api_web  # noqa: E402


class ConversationConflictError(RuntimeError):
    pass


@dataclass
class _FakeConversation:
    cid: str
    history: str = "[]"


@dataclass
class _FakeLLMResp:
    completion_text: str


class _FakeConversationManager:
    def __init__(self) -> None:
        self.curr_cid: str | None = "cid-1"
        self.conversations: dict[str, _FakeConversation] = {
            "cid-1": _FakeConversation(cid="cid-1", history="[]")
        }
        self.added_pairs: list[tuple[str, Any, Any]] = []
        self.conflicts_before_success = 0
        self.always_fail = False

    async def get_curr_conversation_id(self, umo: str) -> str | None:
        return self.curr_cid

    async def new_conversation(self, umo: str) -> str:
        cid = f"cid-new-{len(self.conversations) + 1}"
        self.curr_cid = cid
        self.conversations[cid] = _FakeConversation(cid=cid, history="[]")
        return cid

    async def get_conversation(
        self, umo: str, cid: str, create_if_not_exists: bool = False
    ) -> _FakeConversation | None:
        conv = self.conversations.get(cid)
        if conv is None and create_if_not_exists:
            new_cid = await self.new_conversation(umo)
            return self.conversations[new_cid]
        return conv

    async def add_message_pair(
        self, cid: str, user_message: Any, assistant_message: Any
    ) -> None:
        if cid not in self.conversations:
            raise ValueError("Conversation not found")
        if self.always_fail:
            raise RuntimeError("db unavailable")
        if self.conflicts_before_success > 0:
            self.conflicts_before_success -= 1
            raise ConversationConflictError("stale leaf")
        self.added_pairs.append((cid, user_message, assistant_message))


class _FakePersonaManager:
    def __init__(self) -> None:
        self.persona: dict[str, Any] = {
            "name": "星喵",
            "prompt": "你是可爱的星喵。",
            "begin_dialogs": ["你好", "喵呜，主人好呀！"],
            "_begin_dialogs_processed": [
                {"role": "user", "content": "你好", "_no_save": True},
                {"role": "assistant", "content": "喵呜，主人好呀！", "_no_save": True},
            ],
        }

    async def get_default_persona_v3(self, umo: str) -> dict[str, Any]:
        return self.persona


class _FakeContext:
    def __init__(self) -> None:
        self.registered_web_apis: list[tuple[str, Any, list[str], str]] = []
        self.conversations = _FakeConversationManager()
        self.persona_manager = _FakePersonaManager()
        self.platforms: dict[str, object] = {"weixin_personal_ujmr": object()}
        self.session_cfg: dict[str, Any] = {
            "agent": {"runtime": "astrbot", "config": {"persona": {"persona_id": "星喵"}}},
            "provider_settings": {"datetime_system_prompt": True},
            "timezone": "Asia/Shanghai",
        }
        self.provider_id: str | None = "deepseek/deepseek-flash"
        self.llm_calls: list[dict[str, Any]] = []
        self.llm_reply_text: str = "喵~ 实验脚本已经跑完啦！"
        self.llm_exc: Exception | None = None
        self.sent_messages: list[tuple[str, Any]] = []
        self.send_return: bool = True
        self.send_exc: Exception | None = None

    def register_web_api(self, route, view_handler, methods, desc):
        for idx, api in enumerate(self.registered_web_apis):
            if api[0] == route and api[2] == methods:
                self.registered_web_apis[idx] = (route, view_handler, methods, desc)
                return
        self.registered_web_apis.append((route, view_handler, methods, desc))

    def get_platform_inst(self, platform_id: str):
        return self.platforms.get(platform_id)

    def get_config(self, umo: str | None = None):
        return self.session_cfg

    async def get_current_chat_provider_id(self, umo: str) -> str:
        if not self.provider_id:
            raise RuntimeError("Provider not found")
        return self.provider_id

    async def llm_generate(self, **kwargs):
        self.llm_calls.append(kwargs)
        if self.llm_exc is not None:
            raise self.llm_exc
        return _FakeLLMResp(completion_text=self.llm_reply_text)

    async def send_message(self, session: str, message_chain: Any) -> bool:
        if self.send_exc is not None:
            raise self.send_exc
        self.sent_messages.append((session, message_chain))
        return self.send_return


def _resp_status_and_body(resp: Any) -> tuple[int, dict[str, Any]]:
    if hasattr(resp, "status_code") and hasattr(resp, "body"):
        body = resp.body
        if isinstance(body, (bytes, bytearray)):
            return resp.status_code, json.loads(body.decode("utf-8"))
        return resp.status_code, body
    raise AssertionError(f"Unexpected response object: {resp!r}")


class ExternalNotifyPluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.ctx = _FakeContext()
        self.umo = "weixin_personal_ujmr:FriendMessage:o9cq800@im.wechat"
        self.config = {
            "target_umo": self.umo,
            "extra_token": "",
            "notify_system_prompt": "",
            "max_context_messages": 0,
        }
        self.plugin = plugin_module.ExternalNotifyPlugin(self.ctx, self.config)
        api_web.request.headers = {}
        api_web.request._json_body = None

    async def test_route_registration_and_terminate_cleanup(self) -> None:
        self.assertEqual(self.ctx.registered_web_apis, [])
        await self.plugin.initialize()
        self.assertEqual(len(self.ctx.registered_web_apis), 1)
        self.assertEqual(self.ctx.registered_web_apis[0][0], plugin_module.NOTIFY_ROUTE)
        replacement = plugin_module.ExternalNotifyPlugin(self.ctx, self.config)
        await replacement.initialize()
        await self.plugin.terminate()
        self.assertEqual(len(self.ctx.registered_web_apis), 1)
        self.assertEqual(self.ctx.registered_web_apis[0][1], replacement.handle_notify)
        await replacement.terminate()
        self.assertEqual(self.ctx.registered_web_apis, [])

    async def test_non_ascii_token(self) -> None:
        self.config["extra_token"] = "测试令牌"
        api_web.request._json_body = {"message": "hello", "use_llm": False}
        for token, expected in [("wrong", 401), ("测试令牌", 200)]:
            api_web.request.headers = {"X-Notify-Token": token}
            self.assertEqual((await self.plugin.handle_notify()).status_code, expected)

    async def test_direct_mode_preserves_whitespace(self) -> None:
        raw = "  日志\n    code\t\n"
        api_web.request._json_body = {"message": raw, "use_llm": False}
        _, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(body["data"]["sent_message"], raw)
        self.assertEqual(self.ctx.sent_messages[0][1].chain, [raw])
        _, user, assistant = self.ctx.conversations.added_pairs[0]
        self.assertEqual(user.content[0].text, f"[外部系统通知（已直发）]\n{raw}")
        self.assertEqual(assistant.content[0].text, raw)

    async def test_busy_session_delays_delivery(self) -> None:
        for use_llm in (False, True):
            with self.subTest(use_llm=use_llm):
                self.ctx.sent_messages.clear()
                api_web.request._json_body = {"message": "等待", "use_llm": use_llm}
                async with self.plugin._acquire_session_lock(self.umo):
                    task = asyncio.create_task(self.plugin.handle_notify())
                    await asyncio.sleep(0)
                    self.assertFalse(task.done())
                    self.assertEqual(self.ctx.sent_messages, [])
                    self.assertEqual(len(self.ctx.llm_calls), int(use_llm))
                response = await asyncio.wait_for(task, timeout=1)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(self.ctx.sent_messages), 1)

    async def test_lock_scope_by_mode(self) -> None:
        events = []

        @asynccontextmanager
        async def lock(umo):
            events.append("enter")
            try:
                yield
            finally:
                events.append("exit")

        def track(name, original):
            async def tracked(*args, **kwargs):
                events.append(name)
                return await original(*args, **kwargs)
            return tracked

        self.plugin._acquire_session_lock = lock
        self.ctx.llm_generate = track("generate", self.ctx.llm_generate)
        self.ctx.send_message = track("send", self.ctx.send_message)
        manager = self.ctx.conversations
        manager.add_message_pair = track("save", manager.add_message_pair)
        manager.get_conversation = track("read", manager.get_conversation)
        for use_llm, limit, prefix in [
            (False, 0, ["enter"]),
            (True, 0, ["generate", "enter"]),
            (True, 2, ["enter", "read", "generate"]),
        ]:
            with self.subTest(use_llm=use_llm, limit=limit):
                events.clear()
                self.config["max_context_messages"] = limit
                api_web.request._json_body = {"message": "测试", "use_llm": use_llm}
                self.assertEqual((await self.plugin.handle_notify()).status_code, 200)
                self.assertEqual(events, prefix + ["send", "save", "exit"])

    async def test_llm_error_releases_lock_without_sending(self) -> None:
        self.config["max_context_messages"] = 2
        api_web.request._json_body = {"message": "测试"}
        self.ctx.llm_reply_text = "  "
        for error in (RuntimeError("unavailable"), None):
            self.ctx.llm_exc = error
            response = await asyncio.wait_for(self.plugin.handle_notify(), timeout=1)
            self.assertEqual(response.status_code, 502)
        self.assertEqual(self.ctx.sent_messages, [])
        self.assertEqual(self.ctx.conversations.added_pairs, [])
        self.ctx.llm_reply_text = "恢复"
        response = await asyncio.wait_for(self.plugin.handle_notify(), timeout=1)
        self.assertEqual(response.status_code, 200)

    async def test_send_failure_releases_lock(self) -> None:
        for use_llm in (False, True):
            api_web.request._json_body = {"message": "测试", "use_llm": use_llm}
            for error, expected in [(RuntimeError(), 502), (ValueError(), 503), (None, 200)]:
                self.ctx.send_exc = error
                response = await asyncio.wait_for(self.plugin.handle_notify(), timeout=1)
                self.assertEqual(response.status_code, expected)
        self.assertEqual(len(self.ctx.conversations.added_pairs), 2)

    async def test_extra_token_validation(self) -> None:
        self.config["extra_token"] = "secret-123"
        api_web.request._json_body = {"message": "hello", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 401)
        self.assertEqual(body["status"], "error")

        api_web.request.headers = {"X-Notify-Token": "wrong"}
        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 401)

        api_web.request.headers = {"X-Notify-Token": "secret-123"}
        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

    async def test_request_validation_errors(self) -> None:
        # Non-JSON
        api_web.request._json_body = None
        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 400)

        # Empty message
        api_web.request._json_body = {"message": "   "}
        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 400)

        # Non-boolean use_llm
        api_web.request._json_body = {"message": "hi", "use_llm": "true"}
        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 400)

        # Missing target_umo
        self.config["target_umo"] = ""
        api_web.request._json_body = {"message": "hi"}
        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 503)

    async def test_llm_mode_default_zero_context_no_tools(self) -> None:
        self.ctx.conversations.conversations["cid-1"].history = json.dumps(
            [
                {"role": "user", "content": "旧消息"},
                {"role": "assistant", "content": "旧回复"},
            ],
            ensure_ascii=False,
        )
        api_web.request._json_body = {"message": "实验脚本执行完成"}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["data"]["mode"], "llm")
        self.assertEqual(body["data"]["sent_message"], "喵~ 实验脚本已经跑完啦！")
        self.assertEqual(body["data"]["conversation_id"], "cid-1")
        self.assertTrue(body["data"]["history_saved"])

        # Verify LLM call had tools=None and did NOT inject old conversation history
        self.assertEqual(len(self.ctx.llm_calls), 1)
        call = self.ctx.llm_calls[0]
        self.assertIsNone(call["tools"])
        self.assertEqual(call["chat_provider_id"], "deepseek/deepseek-flash")
        self.assertEqual(call["prompt"], "[外部系统通知]\n实验脚本执行完成")
        self.assertEqual(len(call["contexts"]), 2)  # only begin_dialogs
        self.assertIn("<persona_instructions>", call["system_prompt"])
        self.assertIn("你是可爱的星喵。", call["system_prompt"])
        self.assertIn("<current_datetime>", call["system_prompt"])
        self.assertIn("<external_notification_instructions>", call["system_prompt"])

        # Verify sent to WeChat & persisted pair
        self.assertEqual(len(self.ctx.sent_messages), 1)
        self.assertEqual(self.ctx.sent_messages[0][0], self.umo)
        self.assertEqual(self.ctx.sent_messages[0][1].chain, ["喵~ 实验脚本已经跑完啦！"])

        self.assertEqual(len(self.ctx.conversations.added_pairs), 1)
        cid, user_seg, asst_seg = self.ctx.conversations.added_pairs[0]
        self.assertEqual(cid, "cid-1")
        self.assertEqual(user_seg.content[0].text, "[外部系统通知]\n实验脚本执行完成")
        self.assertEqual(asst_seg.content[0].text, "喵~ 实验脚本已经跑完啦！")

    async def test_llm_mode_with_context_window_and_tool_sanitization(self) -> None:
        self.config["max_context_messages"] = 2
        self.ctx.conversations.conversations["cid-1"].history = json.dumps(
            [
                {"role": "user", "content": "帮我查一下天气"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": "call_1", "function": {"name": "search"}}],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": "晴天"},
                {"role": "assistant", "content": "今天是晴天哦~"},
                {"role": "user", "content": "好的谢谢"},
            ],
            ensure_ascii=False,
        )
        api_web.request._json_body = {"message": "备份成功", "use_llm": True}

        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)

        contexts = self.ctx.llm_calls[0]["contexts"]
        # 2 begin_dialogs + 2 sanitized recent messages (excluding tool & empty tool_call assistant)
        self.assertEqual(len(contexts), 4)
        self.assertEqual(contexts[2], {"role": "assistant", "content": "今天是晴天哦~"})
        self.assertEqual(contexts[3], {"role": "user", "content": "好的谢谢"})

    async def test_direct_mode_delivers_raw_and_saves_pair(self) -> None:
        self.ctx.provider_id = None  # direct mode must work even without LLM provider
        api_web.request._json_body = {"message": "磁盘使用率 92%", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["mode"], "direct")
        self.assertEqual(body["data"]["sent_message"], "磁盘使用率 92%")
        self.assertTrue(body["data"]["history_saved"])
        self.assertEqual(len(self.ctx.llm_calls), 0)

        self.assertEqual(self.ctx.sent_messages[0][1].chain, ["磁盘使用率 92%"])
        cid, user_seg, asst_seg = self.ctx.conversations.added_pairs[0]
        self.assertEqual(cid, "cid-1")
        self.assertEqual(user_seg.content[0].text, "[外部系统通知（已直发）]\n磁盘使用率 92%")
        self.assertEqual(asst_seg.content[0].text, "磁盘使用率 92%")

    async def test_delivery_failure_does_not_write_history(self) -> None:
        self.ctx.send_exc = RuntimeError("weixin_oc: missing context_token")
        api_web.request._json_body = {"message": "测试失败", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 502)
        self.assertEqual(body["status"], "error")
        self.assertEqual(self.ctx.conversations.added_pairs, [])

    async def test_auto_creates_conversation_when_none_selected(self) -> None:
        self.ctx.conversations.curr_cid = None
        api_web.request._json_body = {"message": "首次通知", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertTrue(body["data"]["conversation_id"].startswith("cid-new-"))
        self.assertTrue(body["data"]["history_saved"])

    async def test_stale_selection_recovers_without_resending(self) -> None:
        self.ctx.conversations.curr_cid = "deleted"
        api_web.request._json_body = {"message": "通知", "use_llm": False}
        _, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertTrue(body["data"]["history_saved"])
        self.assertEqual(len(self.ctx.sent_messages), 1)
        self.assertEqual(len(self.ctx.conversations.added_pairs), 1)
        self.assertEqual(body["data"]["conversation_id"], self.ctx.conversations.curr_cid)
        self.assertNotEqual(body["data"]["conversation_id"], "deleted")

    async def test_conflict_retry_succeeds(self) -> None:
        self.ctx.conversations.conflicts_before_success = 2
        api_web.request._json_body = {"message": "并发通知", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertTrue(body["data"]["history_saved"])
        self.assertEqual(len(self.ctx.conversations.added_pairs), 1)

    async def test_history_failure_still_returns_200_with_flag(self) -> None:
        self.ctx.conversations.always_fail = True
        api_web.request._json_body = {"message": "已发送但存库失败", "use_llm": False}

        status, body = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        self.assertFalse(body["data"]["history_saved"])
        self.assertEqual(len(self.ctx.sent_messages), 1)

    async def test_core_session_lock_is_used_when_available(self) -> None:
        entered: list[str] = []

        class _FakeLockMgr:
            @asynccontextmanager
            async def acquire_lock(self, umo: str):
                entered.append(umo)
                yield

        old = plugin_module._core_session_lock_manager
        plugin_module._core_session_lock_manager = _FakeLockMgr()
        try:
            api_web.request._json_body = {"message": "加锁测试", "use_llm": False}
            status, _ = _resp_status_and_body(await self.plugin.handle_notify())
            self.assertEqual(status, 200)
            self.assertEqual(entered, [self.umo])
        finally:
            plugin_module._core_session_lock_manager = old

    async def test_persona_none_is_respected(self) -> None:
        self.ctx.session_cfg["agent"]["config"]["persona"]["persona_id"] = "[%None]"
        api_web.request._json_body = {"message": "无预设人设测试", "use_llm": True}

        status, _ = _resp_status_and_body(await self.plugin.handle_notify())
        self.assertEqual(status, 200)
        call = self.ctx.llm_calls[0]
        self.assertNotIn("<persona_instructions>", call["system_prompt"])
        self.assertEqual(call["contexts"], [])


if __name__ == "__main__":
    unittest.main()
