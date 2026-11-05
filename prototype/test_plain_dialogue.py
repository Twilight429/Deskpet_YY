"""Regression checks for the temporary LLM text -> TTS route."""
import json
import unittest

from deepseek_client import DeepSeekClient, DeepSeekError
from plain_dialogue import ChatSession, prepare, commit
from test_dialogue import Opener, KEY


class PlainDialogueTests(unittest.TestCase):
    def test_context_contains_only_prompt_and_recent_chat(self):
        session=ChatSession()
        commit(session,prepare(session,"你好"),"你好呀。")
        messages=prepare(session,"她是个好女孩").messages
        self.assertEqual([m["role"] for m in messages],["system","user","assistant","user"])
        for name in ("visible_nodes","memory_nodes","shared_memories","DEMO-","输出协议"):
            self.assertNotIn(name,json.dumps(messages,ensure_ascii=False))

    def test_recent_context_keeps_six_complete_rounds(self):
        session=ChatSession()
        for i in range(10):commit(session,prepare(session,str(i)),f"答{i}")
        turn=prepare(session,"新消息")
        self.assertEqual(len(turn.messages),14)
        self.assertEqual(turn.messages[1]["content"],"4")

    def test_format_and_role_metadata_do_not_gate_text(self):
        session=ChatSession()
        text="**她很好**，TTS 可以试试。"+"好"*180
        self.assertTrue(commit(session,prepare(session,"她是个好女孩"),text))
        self.assertEqual(session.history[-1]["text"],text)

    def test_reset_prevents_old_reply_from_returning(self):
        session=ChatSession();turn=prepare(session,"你好")
        session.reset_chat()
        self.assertFalse(commit(session,turn,"旧回复"))
        self.assertEqual(session.history,[])

    def test_text_request_has_no_json_response_format(self):
        content="她是个好女孩，你为什么这么说呢？"
        opener=Opener({"choices":[{"finish_reason":"stop","message":{"content":content,"reasoning_content":"隐藏推理"}}]})
        result=DeepSeekClient(KEY,opener=opener).complete_text(prepare(ChatSession(),"她是个好女孩").messages)
        body=json.loads(opener.calls[0][0].data)
        self.assertNotIn("response_format",body)
        self.assertEqual(body["thinking"],{"type":"disabled"})
        self.assertEqual(result,content)

    def test_json_looking_content_is_still_plain_text(self):
        content='{"text":"用户要求展示 JSON 时也不做角色协议解析"}'
        opener=Opener({"choices":[{"finish_reason":"stop","message":{"content":content}}]})
        self.assertEqual(DeepSeekClient(KEY,opener=opener).complete_text([]),content)

    def test_missing_empty_or_interrupted_content_is_an_api_error(self):
        for choice in ({},{"finish_reason":"stop","message":{"content":"  "}},
                       {"finish_reason":"length","message":{"content":"未完成"}}):
            with self.subTest(choice=choice),self.assertRaises(DeepSeekError):
                DeepSeekClient(KEY,opener=Opener({"choices":[choice]})).complete_text([])


if __name__=="__main__":unittest.main(verbosity=2)
