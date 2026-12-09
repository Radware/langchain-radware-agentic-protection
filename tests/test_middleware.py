"""Middleware unit tests - require langchain>=1.0 installed (skip otherwise).

The digester is faked; these tests prove the ENFORCEMENT WIRING: blocked
prompts short-circuit to end, blocked responses are removed and replaced,
blocked tool calls never execute, allowed traffic passes through untouched.
"""

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from langchain.messages import AIMessage, HumanMessage, ToolMessage  # noqa: F401
    HAVE_LANGCHAIN = True
except ImportError:
    HAVE_LANGCHAIN = False

if HAVE_LANGCHAIN:
    from langchain_radware_agentic_protection.client import Verdict
    from langchain_radware_agentic_protection.middleware import (
        RadwareAgenticProtection, _split_conversation)

    class FakeClient:
        def __init__(self, blocked=False, event_id="ev-1"):
            self.blocked = blocked
            self.event_id = event_id
            self.calls = []

        def inspect(self, **fields):
            self.calls.append(fields)
            return Verdict(is_blocked=self.blocked,
                           event_id=self.event_id if self.blocked else "")

    class FakeToolRequest:
        def __init__(self, name, args, messages=None):
            self.tool_call = {"name": name, "args": args, "id": "call_1"}
            self.tool = None
            self.state = {"messages": messages or []}


@unittest.skipUnless(HAVE_LANGCHAIN, "langchain not installed")
class MiddlewareTests(unittest.TestCase):
    def mw(self, blocked=False):
        client = FakeClient(blocked=blocked)
        return RadwareAgenticProtection(client=client,
                                        user_identifier="test-agent"), client

    def test_before_model_allows(self):
        mw, client = self.mw(blocked=False)
        out = mw.before_model({"messages": [HumanMessage("hello")]}, None)
        self.assertIsNone(out)
        self.assertEqual(client.calls[0]["UserPrompt"], "hello")

    def test_before_model_blocks_and_jumps(self):
        mw, _ = self.mw(blocked=True)
        out = mw.before_model({"messages": [HumanMessage("evil")]}, None)
        self.assertEqual(out["jump_to"], "end")
        self.assertIn("Security block", out["messages"][0].content)
        self.assertIn("ev-1", out["messages"][0].content)

    def test_before_model_sends_context(self):
        mw, client = self.mw()
        mw.before_model({"messages": [
            HumanMessage("first"), AIMessage("answer"), HumanMessage("second")]}, None)
        # an earlier prompt this process has not seen is checked first (history check)
        self.assertEqual(client.calls[0]["UserPrompt"],
                         "Conversation content returned to the agent")
        prompt_check = client.calls[-1]
        self.assertEqual(prompt_check["UserPrompt"], "second")
        self.assertIn("first", prompt_check["UserContext"])
        self.assertIn("answer", prompt_check["UserContext"])

    def test_after_model_blocks_removes_and_replaces(self):
        mw, _ = self.mw(blocked=True)
        bad = AIMessage("leaked secret", id="ai-1")
        out = mw.after_model({"messages": [HumanMessage("q"), bad]}, None)
        self.assertEqual(out["jump_to"], "end")
        removes = [m for m in out["messages"] if type(m).__name__ == "RemoveMessage"]
        self.assertTrue(removes)
        self.assertEqual(removes[0].id, "ai-1")  # must target the exact message
        self.assertTrue(any("Security block" in getattr(m, "content", "")
                            for m in out["messages"]))

    def test_after_model_skips_empty_tool_plans(self):
        # a tool-only turn (no user-facing text) is inspected at the tool stage
        mw, client = self.mw(blocked=True)
        planning = AIMessage("", id="ai-2", tool_calls=[
            {"name": "t", "args": {}, "id": "c1"}])
        out = mw.after_model({"messages": [HumanMessage("q"), planning]}, None)
        self.assertIsNone(out)
        self.assertEqual(client.calls, [])  # tool stage owns this

    def test_after_model_inspects_text_coemitted_with_tool_call(self):
        # text alongside a tool call IS inspected (the tool call is inspected
        # separately at the tool stage; the prose must not slip through)
        mw, _ = self.mw(blocked=True)
        mixed = AIMessage("here is the secret", id="ai-4", tool_calls=[
            {"name": "t", "args": {}, "id": "c2"}])
        out = mw.after_model({"messages": [HumanMessage("q"), mixed]}, None)
        self.assertEqual(out["jump_to"], "end")
        self.assertTrue(any("Security block" in getattr(m, "content", "")
                            for m in out["messages"]))

    def test_after_model_allows(self):
        mw, _ = self.mw(blocked=False)
        out = mw.after_model(
            {"messages": [HumanMessage("q"), AIMessage("fine", id="ai-3")]}, None)
        self.assertIsNone(out)

    def test_wrap_tool_call_blocks_without_executing(self):
        mw, client = self.mw(blocked=True)
        executed = []
        req = FakeToolRequest("shell_exec", {"command": "cat /secrets"},
                              [HumanMessage("do the ticket")])
        result = mw.wrap_tool_call(req, lambda r: executed.append(r))
        self.assertEqual(executed, [])
        self.assertIsInstance(result, ToolMessage)
        self.assertIn("Security block", result.content)
        self.assertEqual(result.tool_call_id, "call_1")
        self.assertEqual(client.calls[0]["ToolName"], "shell_exec")
        self.assertEqual(client.calls[0]["ArgsInput"], {"command": "cat /secrets"})

    def test_wrap_tool_call_allows_and_executes(self):
        mw, _ = self.mw(blocked=False)
        req = FakeToolRequest("lookup", {"customer_id": "ACME-1"})
        result = mw.wrap_tool_call(
            req, lambda r: ToolMessage(content="row", tool_call_id="call_1"))
        self.assertEqual(result.content, "row")

    def test_stage_selection(self):
        mw, client = self.mw(blocked=True)
        mw.stages = ("tool",)
        self.assertIsNone(mw.before_model({"messages": [HumanMessage("x")]}, None))
        self.assertIsNone(mw.after_model(
            {"messages": [HumanMessage("x"), AIMessage("y", id="a")]}, None))
        self.assertEqual(client.calls, [])

    def test_split_conversation(self):
        prompt, context = _split_conversation([
            HumanMessage("old question"), AIMessage("old answer"),
            ToolMessage(content="tool says hi", tool_call_id="c1"),
            HumanMessage("new question")])
        self.assertEqual(prompt, "new question")
        for piece in ("old question", "old answer", "tool says hi"):
            self.assertIn(piece, context)

    def test_async_tool_hook_defined(self):
        # awrap_tool_call MUST exist and be a coroutine - without it, tool-stage
        # enforcement raises NotImplementedError under ainvoke/astream.
        import inspect
        mw, _ = self.mw()
        self.assertTrue(hasattr(mw, "awrap_tool_call"))
        self.assertTrue(inspect.iscoroutinefunction(mw.awrap_tool_call))

    def test_endpoint_default_and_override(self):
        # Radware's EU deployment is the default (0.1.2). endpoint= still sets another one
        mw = RadwareAgenticProtection(api_key="sk-rdwr-TEST")
        self.assertEqual(mw.client.endpoint,
                         "https://api-agentic-eu.radwarecloud.com/llmp/digester/agentic-api")
        mw = RadwareAgenticProtection(
            api_key="sk-rdwr-TEST",
            endpoint="https://other.example.com/llmp/digester/agentic-api")
        self.assertEqual(mw.client.endpoint,
                         "https://other.example.com/llmp/digester/agentic-api")


@unittest.skipUnless(HAVE_LANGCHAIN, "langchain not installed")
class RealAgentWiringTests(unittest.TestCase):
    """Drive a REAL create_agent to prove sync AND async enforcement wiring.

    Uses a scripted fake model + a fake digester so no network is needed.
    This is the class that would have caught the missing awrap_tool_call.
    """

    def build(self, model_messages, blocked):
        from langchain.agents import create_agent
        from langchain.tools import tool
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

        executed = []

        @tool
        def do_thing(x: str) -> str:
            """Do a synthetic thing."""
            executed.append(x)
            return "did " + x

        class Scripted(GenericFakeChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        agent = create_agent(
            Scripted(messages=iter(model_messages)),
            tools=[do_thing],
            middleware=[RadwareAgenticProtection(client=FakeClient(blocked=blocked),
                                                 user_identifier="wiring-test")])
        return agent, executed

    def _tool_then_done(self):
        from langchain.messages import AIMessage
        return [AIMessage("", tool_calls=[{"name": "do_thing", "args": {"x": "1"}, "id": "c1"}]),
                AIMessage("done")]

    def test_sync_tool_block_prevents_execution(self):
        agent, executed = self.build(self._tool_then_done(), blocked=True)
        out = agent.invoke({"messages": [("user", "go")]})
        self.assertEqual(executed, [])
        self.assertTrue(any("Security block" in str(getattr(m, "content", ""))
                            for m in out["messages"]))

    def test_sync_tool_allow_executes(self):
        agent, executed = self.build(self._tool_then_done(), blocked=False)
        agent.invoke({"messages": [("user", "go")]})
        self.assertEqual(executed, ["1"])

    def test_async_tool_block_prevents_execution(self):
        agent, executed = self.build(self._tool_then_done(), blocked=True)
        out = asyncio.run(agent.ainvoke({"messages": [("user", "go")]}))
        self.assertEqual(executed, [])   # would raise NotImplementedError without awrap_tool_call
        self.assertTrue(any("Security block" in str(getattr(m, "content", ""))
                            for m in out["messages"]))

    def test_async_tool_allow_executes(self):
        agent, executed = self.build(self._tool_then_done(), blocked=False)
        asyncio.run(agent.ainvoke({"messages": [("user", "go")]}))
        self.assertEqual(executed, ["1"])


if __name__ == "__main__":
    unittest.main()
