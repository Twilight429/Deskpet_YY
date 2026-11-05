"""Native controller regression checks without creating desktop windows."""
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
import wave

from plain_dialogue import ChatSession, prepare
from pet_app import PetApp


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="controller-check-",dir=Path(__file__).parent)
        self.app=PetApp.__new__(PetApp)
        self.app.root=Mock();self.app.voice=Mock();self.app.closed=False;self.app.panel=None
        self.app.engine=ChatSession()
        self.app.request_id=5;self.app.network_cancel=threading.Event();self.app.pending_turn=None;self.app.busy=True
        self.app.voice_job="new-audio";self.app.last_audio="old.wav";self.app.last_spoken_text="旧进度的内容"
        self.app.events=queue.Queue();self.app.current_page="chat"
        self.sound=patch("pet_app.winsound.PlaySound");self.play=self.sound.start()
    def tearDown(self):self.sound.stop();self.temp.cleanup()
    def test_invalidate_removes_replayable_old_content(self):
        self.app.invalidate_turn()
        self.assertIsNone(self.app.last_audio);self.assertEqual(self.app.last_spoken_text,"")
        self.assertTrue(self.app.network_cancel.is_set());self.assertFalse(self.app.busy)
    def test_stale_audio_event_never_plays(self):
        self.app.events.put(("voice",{"id":"old-audio","kind":"done","path":"should-not-play.wav","seconds":1}))
        self.app.poll_events();self.play.assert_not_called()
    def test_stale_network_response_never_commits(self):
        self.app.events.put(("reply",4,None,{"text":"旧上下文"},None))
        self.app.poll_events();self.assertEqual(self.app.engine.history,[])
    def test_missing_key_keeps_draft_and_opens_configuration(self):
        self.app.busy=False;self.app.entry=Mock();self.app.entry.get.return_value="你好"
        self.app.connections=Mock();self.app.connections.values={"online_enabled":True};self.app.connections.api_key.return_value=""
        self.app.connection_dialog=Mock()
        self.app.send();self.app.connection_dialog.assert_called_once();self.app.entry.delete.assert_not_called()
    def test_cached_replay_does_not_resynthesize(self):
        path=Path(self.temp.name)/"cached.wav"
        with wave.open(str(path),"wb") as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(48000);audio.writeframes(b"\0\0"*4800)
        self.app.last_audio=str(path)
        self.app.speak()
        self.app.voice.submit.assert_not_called()
        self.assertEqual(self.play.call_count,2) # stop previous audio, then replay cache
        self.assertEqual(self.play.call_args.args[0],str(path))

    def test_plain_model_text_is_sent_unchanged_to_speech(self):
        self.app.connections=Mock()
        self.app.connections.values={"voice_enabled":True,"voice_speed":1.0,"voice_steps":16}
        self.app.bubble=Mock();self.app.emotion=Mock()
        turn=prepare(self.app.engine,"她是个好女孩")
        text="是呀，她很好。你说的 TTS，我也想听听。"
        self.app.accept_reply(turn,text)
        self.assertEqual(self.app.engine.history[-1]["text"],text)
        self.app.voice.submit.assert_called_once_with(text,1.0,16)

    def test_story_keywords_use_llm_without_local_story_gate(self):
        self.app.busy=False
        self.app.connections=Mock()
        self.app.connections.values={"online_enabled":True,"model":"unit-test-model","voice_enabled":False}
        self.app.connections.api_key.return_value="unit-test-not-a-real-key"
        text="后面剧情会怎样？"
        with patch("pet_app.DeepSeekClient") as client, patch("pet_app.threading.Thread") as thread:
            client.return_value.complete_text.return_value="这就是一条普通文本回复。"
            thread.side_effect=lambda **kw:Mock(start=kw["target"])
            self.app.start_reply(text)
            client.return_value.complete_text.assert_called_once()
            self.assertEqual(client.return_value.complete_text.call_args.args[0][-1]["content"],text)
            self.app.bubble=Mock();self.app.emotion=Mock()
            self.app.poll_events()
        self.assertEqual(self.app.engine.history[-1]["text"],"这就是一条普通文本回复。")


if __name__=="__main__":unittest.main(verbosity=2)
