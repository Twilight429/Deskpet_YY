"""Native controller regression checks without creating desktop windows."""
from pathlib import Path
import json
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
import wave

from plain_dialogue import ChatSession, prepare
from pet_app import PetApp
from story_store import StoryStore
from test_story_store import material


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
    def test_ocr_display_keeps_manual_correction_on_resume(self):
        self.app.story=StoryStore(Path(self.temp.name)/'story.sqlite3')
        self.app.story.append_subtitle('错字原文','错误正文','错误姓名')
        self.app.story.correct_latest_subtitle('正确正文','正确姓名','错字原文')
        self.app.ocr=Mock();self.app.ocr.generation=7
        self.app.events.put(('ocr',{'generation':7,'kind':'subtitle','raw':'错字原文','text':'错误正文','speaker':'错误姓名','confidence':None}))
        self.app.poll_events()
        self.assertEqual(self.app.ocr_last,'正确姓名：正确正文')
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
        with patch("pet_app.create_chat_model") as client, patch("pet_app.threading.Thread") as thread:
            client.return_value.complete_text.return_value="这就是一条普通文本回复。"
            thread.side_effect=lambda **kw:Mock(start=kw["target"])
            self.app.start_reply(text)
            client.return_value.complete_text.assert_called_once()
            self.assertEqual(client.return_value.complete_text.call_args.args[0][-1]["content"],text)
            self.app.bubble=Mock();self.app.emotion=Mock()
            self.app.poll_events()
        self.assertEqual(self.app.engine.history[-1]["text"],"这就是一条普通文本回复。")

    def source_fixture(self):
        self.app.story=StoryStore(Path(self.temp.name)/'story.sqlite3')
        self.app.story.set_completed('chapter1-act5')
        item={**material('withdrawn','chapter1-act5',text='灯塔旧资料只可用于撤回测试。'),'managed_source':'huiji'}
        self.app.story.import_materials([item])
        self.app.engine=ChatSession(self.app.story)
        self.app.sources=Mock();self.app.sources.cache.reviewed_materials.return_value=[]
        self.app.bubble=Mock();self.app.emotion=Mock()
        return item

    def test_source_metadata_change_publishes_once_with_normalized_categories(self):
        item=self.source_fixture();item={**item,'categories':['时间线'],'review_method':'ai_assisted'}
        self.app.sources.cache.reviewed_materials.return_value=[item]
        self.assertTrue(self.app.publish_sources())
        self.assertEqual(self.app.story.all_materials()[0]['review_method'],'ai_assisted')
        self.assertIn('世界观',self.app.story.all_materials()[0]['categories'])
        revision=self.app.engine.revision
        self.assertFalse(self.app.publish_sources());self.assertEqual(self.app.engine.revision,revision)
        self.assertEqual(item['categories'],['时间线'])

    def test_pending_source_withdrawal_is_checked_before_provider_request(self):
        self.source_fixture();self.app.busy=False
        self.app.connections=Mock();self.app.connections.values={'online_enabled':True,'model':'test','voice_enabled':False}
        self.app.connections.api_key.return_value='unit-test-not-a-real-key'
        with patch('pet_app.create_chat_model') as client,patch('pet_app.threading.Thread') as thread:
            thread.side_effect=lambda **kw:Mock(start=kw['target'])
            client.return_value.complete_text.return_value='已按当前资料回答。'
            self.app.start_reply('灯塔')
            messages=client.return_value.complete_text.call_args.args[0]
            self.assertNotIn('灯塔旧资料',messages[0]['content'])
        self.assertEqual(self.app.story.all_materials(),[])

    def test_source_withdrawal_rejects_response_before_queued_notification(self):
        self.source_fixture();turn=prepare(self.app.engine,'灯塔')
        self.app.accept_reply(turn,'基于已撤回资料的回复')
        self.assertEqual(self.app.engine.history,[])
        self.app.bubble.assert_not_called();self.app.voice.submit.assert_not_called()

    def test_manual_replay_checks_source_before_reusing_cached_audio(self):
        self.source_fixture();path=Path(self.temp.name)/'old.wav'
        with wave.open(str(path),'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(48000);audio.writeframes(b'\0\0'*100)
        self.app.last_audio=str(path)
        with self.assertRaisesRegex(ValueError,'资料已更新'):self.app.speak()
        self.assertTrue(all(call.args[0] is None for call in self.play.call_args_list))
        self.assertIsNone(self.app.last_audio)

    def test_queued_audio_completion_checks_source_before_playback(self):
        self.source_fixture();path=Path(self.temp.name)/'old.wav'
        with wave.open(str(path),'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(48000);audio.writeframes(b'\0\0'*100)
        self.app.events.put(('voice',{'id':'new-audio','kind':'done','path':str(path),'seconds':.1}))
        self.app.poll_events()
        self.assertTrue(all(call.args[0] is None for call in self.play.call_args_list))
        self.assertIsNone(self.app.last_audio)

    def test_imported_snapshot_is_not_deleted_by_empty_source_cache(self):
        self.source_fixture()
        pack=Path(self.temp.name)/'snapshot.json'
        item={**material('snapshot','chapter1-act5'),'managed_source':'huiji','review_method':'ai_assisted','source_revision':'1'}
        pack.write_text(json.dumps({'schema_version':1,'materials':[item]}),encoding='utf-8')
        self.app.story.import_pack(pack)
        self.app.publish_sources()
        self.assertEqual([m['id'] for m in self.app.story.all_materials()],['snapshot'])
        self.assertIsNone(self.app.story.all_materials()[0].get('managed_source'))
        self.assertEqual(self.app.story.all_materials()[0]['review_method'],'ai_assisted')
        context=self.app.story.context('灯塔')['materials']
        self.assertEqual(context[0]['data_mode'],'fixed_snapshot')
        self.assertEqual(context[0]['source_revision'],'1')


if __name__=="__main__":unittest.main(verbosity=2)
