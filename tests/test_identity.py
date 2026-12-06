"""identity 身份闸测试：没有身份 id 的写侧调用必须失败。"""
import unittest

from liquid_loop.async_context_router import AsyncContextRouter
from liquid_loop.identity import MissingAgentId, require_agent_id
from liquid_loop.topic_derive import ExactSource, MemoryWriteRequest, write_memory


class TestRequireAgentId(unittest.TestCase):
    def test_missing_rejected(self):
        for value in (None, "", "   ", "anonymous", "unknown", "system"):
            with self.assertRaises(MissingAgentId):
                require_agent_id(value)

    def test_invalid_rejected(self):
        for value in ("A", "agent id", "_x", "x", "-bad"):
            with self.assertRaises(MissingAgentId):
                require_agent_id(value)

    def test_valid(self):
        for value in ("doubao", "vera", "marvis", "miaoshou", "agent:probe"):
            self.assertEqual(require_agent_id(value), value)


class TestRouterIdentity(unittest.TestCase):
    def test_router_requires_agent_id(self):
        with self.assertRaises(TypeError):
            AsyncContextRouter()  # 位置参数缺失
        with self.assertRaises(MissingAgentId):
            AsyncContextRouter(agent_id="")

    def test_frame_carries_agent_id(self):
        router = AsyncContextRouter(agent_id="doubao")
        frame = router.publish_plan(0, "初始规划", ["整理桌面"])
        self.assertEqual(frame.agent_id, "doubao")
        self.assertEqual(router.frames[0].to_dict()["agent_id"], "doubao")

    def test_two_agents_do_not_share_frames(self):
        a = AsyncContextRouter(agent_id="doubao")
        b = AsyncContextRouter(agent_id="vera")
        a.publish_plan(0, "a", ["x"])
        self.assertEqual(len(a.frames), 1)
        self.assertEqual(len(b.frames), 0)


class TestMemoryWriteIdentity(unittest.TestCase):
    def _req(self, agent_id):
        src = ExactSource(file="doc.md", lo=0, hi=100, content_hash="h" * 8)
        return MemoryWriteRequest(summary="一段足够长的摘要内容用于通过长度检查", source=src,
                                  agent_id=agent_id, declared_loss=["细节"])

    def test_missing_agent_id_rejected(self):
        with self.assertRaises(MissingAgentId):
            write_memory(self._req(""))

    def test_ticket_carries_agent_id(self):
        out = write_memory(self._req("doubao"))
        self.assertTrue(out["ok"])
        self.assertEqual(out["agent_id"], "doubao")


if __name__ == "__main__":
    unittest.main()
