"""Capture timing, context generation and subtitle stability, without desktop reads."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
import sqlite3

from ocr_capture import SubtitleCapture, Stabilizer, clean_text, extract_subtitle
from story_store import StoryStore
from ocr_engine import prepare_image


class Frame:
    def tobytes(self):return b"same-caption-frame"


class Capture:
    active=True
    ident=(1,1)
    calls=0
    def bounds(self,hwnd):return (0,0,1000,100)
    def identity(self,hwnd):return self.ident
    def foreground(self,hwnd):return self.active
    def grab(self,hwnd,roi):self.calls+=1;return Frame()


class Engine:
    calls=0
    closed=False
    def recognize(self,image):
        self.calls+=1
        return {"text":"秧 秧 漂 泊 者 ， 风 来 了 。","lines":["秧 秧","漂 泊 者 ， 风 来 了 。"]}
    def close(self):self.closed=True


class OcrTests(unittest.TestCase):
    def test_manual_correction_preserves_raw_and_rejects_stale_edit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='ocr-cache-test-') as folder:
            story=StoryStore(Path(folder)/'story.sqlite3');story.append_subtitle('原始错字','错字','秧秧')
            story.correct_latest_subtitle('正确字幕','秧秧','原始错字')
            row=story.recent_subtitles()[0]
            self.assertEqual(row['raw'],'原始错字');self.assertEqual(row['text'],'正确字幕')
            story.append_subtitle('新字幕')
            with self.assertRaises(ValueError):story.correct_latest_subtitle('旧编辑','','原始错字')

    def test_manual_correction_survives_same_raw_caption_after_resume(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='ocr-cache-test-') as folder:
            story=StoryStore(Path(folder)/'story.sqlite3');story.append_subtitle('错字原文','错误正文','错误姓名')
            story.correct_latest_subtitle('正确正文','正确姓名','错字原文')
            self.assertFalse(story.append_subtitle('错字原文','错误正文','错误姓名'))
            self.assertEqual(story.recent_subtitles()[0]['text'],'正确正文')
            self.assertEqual(story.recent_subtitles()[0]['speaker'],'正确姓名')
            story.append_subtitle('错字原文','错误正文','错误姓名',new_occurrence=True)
            self.assertEqual(len(story.recent_subtitles()),2)
            self.assertEqual(story.recent_subtitles()[-1]['text'],'错误正文')

    def test_existing_subtitle_database_migrates_without_losing_text(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='ocr-cache-test-') as folder:
            path=Path(folder)/'story.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE subtitles (id INTEGER PRIMARY KEY,raw TEXT,text TEXT,speaker TEXT,confidence REAL,created REAL,last_seen REAL)')
                db.execute('INSERT INTO subtitles VALUES (1,?,?,?,NULL,?,?)',('原文','现有字幕','姓名',time.time(),time.time()))
            db.close()
            story=StoryStore(path)
            self.assertEqual(story.recent_subtitles()[0]['text'],'现有字幕')
            story.correct_latest_subtitle('纠正后的字幕','姓名','原文')
            self.assertFalse(story.append_subtitle('原文','旧字幕','姓名'))

    def test_expired_subtitles_are_physically_removed_on_restart(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='ocr-cache-test-') as folder:
            path=Path(folder)/'story.sqlite3';story=StoryStore(path)
            story.append_subtitle('过期字幕',now=1)
            restored=StoryStore(path)
            with restored.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM subtitles').fetchone()[0],0)

    def test_chinese_spacing_and_speaker_preserve_raw(self):
        result=extract_subtitle({"lines":["秧 秧","票 泊 者 ， 风 来 了 。"]},["秧秧"])
        self.assertEqual(result["speaker"],"秧秧")
        self.assertEqual(result["text"],"漂泊者,风来了。")
        self.assertIn("票 泊 者",result["raw"])
        self.assertIsNone(result["confidence"])

    def test_latin_word_spaces_not_globally_removed(self):
        self.assertEqual(clean_text("Black Shores"),"Black Shores")
        self.assertEqual(extract_subtitle({'lines':['Black','Shores']})['text'],'Black Shores')
    def test_player_nickname_uses_confirmed_spelling_and_explicit_alias(self):
        result={'lines':['RjIiiZe 亻','你现在想去什么地方？']}
        item=extract_subtitle(result,player_name='R1nZe',player_aliases=['RjIiiZe 亻'])
        self.assertEqual(item['speaker'],'R1nZe');self.assertIn('RjIiiZe 亻',item['raw'])
        self.assertEqual(item['text'],'你现在想去什么地方?')
    def test_nickname_correction_preserves_other_english_words_and_quantities(self):
        result={'lines':['秧秧','RI nZe，你需要20个。Black Shores还有100个。']}
        item=extract_subtitle(result,['秧秧'],player_name='R1nZe')
        self.assertEqual(item['text'],'R1nZe,你需要20个。Black Shores还有100个。')
    def test_similar_unlisted_name_is_not_fuzzily_replaced(self):
        item=extract_subtitle({'lines':['RorZe，你需要20个。']},player_name='R1nZe')
        self.assertTrue(item['text'].startswith('RorZe'))
        unchanged=extract_subtitle({'lines':['1 nze，你需要20个。']},player_aliases=['1 nze'])
        self.assertTrue(unchanged['text'].startswith('1 nze'))
    def test_numeric_nickname_alias_is_not_applied_to_body_quantities(self):
        item=extract_subtitle({'lines':['这里有20个。']},player_name='R1nZe',player_aliases=['20'])
        self.assertEqual(item['text'],'这里有20个。')
    def test_nickname_variants_stabilize_without_duplicate_sentences(self):
        stable=Stabilizer();emitted=[]
        for nickname in ('RI nZe','RjIiiZe 亻','RI nZe','RjIiiZe 亻'):
            item=extract_subtitle({'lines':[nickname,'我们先去看看那边吧。']},player_name='R1nZe',player_aliases=['RjIiiZe 亻'])
            event=stable.observe(item)
            if event:emitted.append(event)
        self.assertEqual(len(emitted),1);self.assertEqual(emitted[0]['speaker'],'R1nZe')

    def test_unknown_speaker_uses_layout_without_needing_story_corpus(self):
        result={'lines':['莉 莉','一段足够长的游戏字幕。'],'image_width':1000,
                'line_details':[{'text':'莉 莉','box':[470,10,60,24]}, {'text':'一段足够长的游戏字幕。','box':[200,70,600,23]}]}
        item=extract_subtitle(result)
        self.assertEqual(item['speaker'],'莉莉');self.assertEqual(item['text'],'一段足够长的游戏字幕。')
        self.assertIn('莉 莉',item['raw'])
    def test_short_body_line_is_not_speaker_when_lines_are_tightly_spaced(self):
        result={'lines':['不要着急','我们会一起找到接下来的方向。'],'image_width':1000,
                'line_details':[{'text':'不要着急','box':[100,10,100,24]}, {'text':'我们会一起找到接下来的方向。','box':[100,40,700,24]}]}
        self.assertEqual(extract_subtitle(result)['speaker'],'')
    def test_missing_or_invalid_layout_does_not_guess_an_unknown_name(self):
        for metadata in ({},{'line_details':[{}],'image_width':1000},{'line_details':[None,None],'image_width':1000}):
            self.assertEqual(extract_subtitle({'lines':['莉莉','一段足够长的游戏字幕。'],**metadata})['speaker'],'')
    def test_disconnected_button_icon_does_not_join_caption(self):
        result={'lines':['莉莉','一段足够长的游戏字幕。','0'],'image_width':1000,'image_height':400,
                'line_details':[{'text':'莉莉','box':[470,10,60,24]}, {'text':'一段足够长的游戏字幕。','box':[200,70,600,23]},
                                {'text':'0','box':[490,300,20,20]}]}
        item=extract_subtitle(result)
        self.assertEqual(item['text'],'一段足够长的游戏字幕。');self.assertEqual(item['speaker'],'莉莉')
        self.assertTrue(item['raw'].endswith('0'))
    def test_genuine_number_caption_near_main_caption_position_is_kept(self):
        result={'lines':['0'],'image_width':1000,'image_height':400,
                'line_details':[{'text':'0','box':[490,70,20,24]}]}
        self.assertEqual(extract_subtitle(result)['text'],'0')
    def test_single_footer_control_glyph_is_not_a_caption(self):
        result={'lines':['A'],'image_width':1000,'image_height':400,
                'line_details':[{'text':'A','box':[490,300,20,20]}]}
        self.assertEqual(extract_subtitle(result)['text'],'')
    def test_known_name_only_in_header_position_is_not_spoken_dialogue(self):
        result={'lines':['秧秧'],'image_width':1000,'image_height':400,'line_details':[{'text':'秧秧','box':[470,10,60,24]}]}
        self.assertEqual(extract_subtitle(result,['秧秧'])['text'],'')
        result['line_details'][0]['box'][1]=80
        self.assertEqual(extract_subtitle(result,['秧秧'])['text'],'秧秧')
    def test_observed_split_chinese_glyphs_preserve_latin_names(self):
        self.assertEqual(clean_text('我 有 点 丿 L 不 习 惯'),'我有点儿不习惯')
        self.assertEqual(clean_text('亻 尔 好 XinZe'),'你好 XinZe')
    def test_caption_preset_scales_within_engine_size_limit(self):
        from PIL import Image
        image=Image.new('RGB',(1536,303),'#dddddd')
        frame=prepare_image(image,'game_subtitles')
        self.assertLessEqual(max(frame.size),2600);self.assertGreater(frame.width,image.width)
        with self.assertRaises(ValueError):prepare_image(image,'unknown')

    def test_oversized_region_stops_without_emitting_unusable_text(self):
        class LargeEngine(Engine):
            def recognize(self,image):return {'lines':['字'*2100]}
        engine=LargeEngine();events=[];ready=threading.Event()
        def callback(event):
            events.append(event)
            if event['kind']=='error':ready.set()
        controller=SubtitleCapture(callback,Path('unused'),Capture(),lambda:engine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(ready.wait(2))
            self.assertFalse(any(e['kind']=='subtitle' for e in events))
        finally:controller.stop()
    def test_missing_image_dependency_reports_error_instead_of_silent_thread_exit(self):
        class MissingEngine(Engine):
            def recognize(self,image):raise ImportError('missing optional image dependency')
        events=[];ready=threading.Event()
        def callback(event):
            events.append(event)
            if event['kind']=='error':ready.set()
        controller=SubtitleCapture(callback,Path('unused'),Capture(),MissingEngine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(ready.wait(2))
            self.assertIn('依赖',next(e['text'] for e in events if e['kind']=='error'))
        finally:controller.stop()

    def test_stability_requires_two_observations_and_no_repeat(self):
        stable=Stabilizer()
        value={"speaker":"秧秧","text":"不要着急。"}
        self.assertIsNone(stable.observe(value))
        self.assertEqual(stable.observe(value),value)
        self.assertIsNone(stable.observe(value))
        stable.reset()
        self.assertIsNone(stable.observe(value))
        self.assertEqual(stable.observe(value),value)

    def test_same_caption_after_sustained_blank_is_a_new_occurrence(self):
        stable=Stabilizer();value={'speaker':'秧秧','text':'再次见到你很高兴。'}
        stable.observe(value);self.assertIsNotNone(stable.observe(value))
        blank={'speaker':'','text':''};stable.observe(blank);stable.observe(blank)
        self.assertIsNone(stable.observe(value));self.assertTrue(stable.observe(value)['after_gap'])
        self.assertIsNone(stable.observe(value))
    def test_single_blank_frame_does_not_duplicate_a_caption(self):
        stable=Stabilizer();value={'speaker':'秧秧','text':'不要着急。'}
        stable.observe(value);stable.observe(value);stable.observe({'speaker':'','text':''})
        self.assertIsNone(stable.observe(value));self.assertIsNone(stable.observe(value))
    def test_speaker_only_is_not_cached_as_dialogue(self):
        stable=Stabilizer();value={'speaker':'秧秧','text':''}
        self.assertIsNone(stable.observe(value));self.assertIsNone(stable.observe(value))
    def test_visible_silence_and_question_reactions_are_preserved(self):
        stable=Stabilizer();silence={'speaker':'秧秧','text':'……'};question={'speaker':'秧秧','text':'？'}
        stable.observe(silence);self.assertIsNotNone(stable.observe(silence))
        stable.observe(question);self.assertIsNotNone(stable.observe(question))
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='ocr-cache-test-') as folder:
            story=StoryStore(Path(folder)/'story.sqlite3')
            self.assertTrue(story.append_subtitle('……','……','秧秧'))
            self.assertTrue(story.append_subtitle('？','？','秧秧'))

    def test_half_written_caption_not_emitted_when_it_keeps_changing(self):
        stable=Stabilizer()
        for text in ("漂","漂泊","漂泊者"):
            self.assertIsNone(stable.observe({"speaker":"","text":text}))
        self.assertIsNotNone(stable.observe({"speaker":"","text":"漂泊者"}))

    def test_same_image_reuses_ocr_and_commits_once(self):
        capture=Capture();engine=Engine();events=[];ready=threading.Event()
        def callback(event):
            events.append(event)
            if event["kind"]=="subtitle":ready.set()
        controller=SubtitleCapture(callback,Path("unused"),capture,lambda:engine)
        try:
            controller.start(1,(0,0,1,1),.3,["秧秧"])
            self.assertTrue(ready.wait(3))
            self.assertEqual(engine.calls,1)
            self.assertEqual(len([e for e in events if e["kind"]=="subtitle"]),1)
        finally:controller.stop()
        self.assertTrue(engine.closed)
        self.assertFalse(controller.running)
    def test_new_speaker_from_long_caption_is_retained_for_later_short_reply(self):
        class ChangingFrame(Frame):
            def __init__(self,value):self.value=value
            def tobytes(self):return self.value
        class ChangingCapture(Capture):
            value=b'long'
            def grab(self,*_):return ChangingFrame(self.value)
        class DialogueEngine(Engine):
            def recognize(self,image):
                if image.value==b'long':
                    return {'lines':['莉莉','我们先在这里稍微等一等吧。'],'image_width':1000,
                            'line_details':[{'text':'莉莉','box':[470,10,60,24]}, {'text':'我们先在这里稍微等一等吧。','box':[200,70,600,23]}]}
                return {'lines':['莉莉','嗯。']}
        capture=ChangingCapture();events=[];ready=threading.Event()
        def callback(event):
            if event['kind']=='subtitle':
                events.append(event);capture.value=b'short'
                if len(events)==2:ready.set()
        controller=SubtitleCapture(callback,Path('unused'),capture,DialogueEngine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(ready.wait(4))
            self.assertEqual([event['speaker'] for event in events],['莉莉','莉莉'])
            self.assertEqual(events[-1]['text'],'嗯。')
        finally:controller.stop()

    def test_background_window_is_not_captured(self):
        capture=Capture();capture.active=False;engine=Engine();waiting=threading.Event()
        controller=SubtitleCapture(lambda e:waiting.set(),Path("unused"),capture,lambda:engine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(waiting.wait(2))
            self.assertEqual(capture.calls,0)
            self.assertEqual(engine.calls,0)
        finally:controller.stop()

    def test_replaced_window_identity_stops_before_reading_it(self):
        capture=Capture();engine=Engine();error=threading.Event()
        def callback(event):
            if event["kind"]=="status":capture.ident=(2,2)
            if event["kind"]=="error":error.set()
        controller=SubtitleCapture(callback,Path("unused"),capture,lambda:engine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(error.wait(2))
            self.assertEqual(capture.calls,1)
        finally:controller.stop()

    def test_invalid_capture_configuration_rejected(self):
        controller=SubtitleCapture(lambda e:None,Path("unused"),Capture(),Engine)
        for roi in ((0,0,0,1),(-1,0,1,1),(0,1,1,0)):
            with self.assertRaises(ValueError):controller.start(1,roi)
    def test_invalid_new_settings_do_not_stop_existing_capture(self):
        ready=threading.Event();engine=Engine();controller=SubtitleCapture(lambda e:ready.set(),Path('unused'),Capture(),lambda:engine)
        try:
            controller.start(1,(0,0,1,1),.3)
            self.assertTrue(ready.wait(2))
            with self.assertRaises(ValueError):controller.start(1,(0,0,1,1),player_name='字'*33)
            self.assertTrue(controller.running);self.assertFalse(engine.closed)
        finally:controller.stop()

    def test_pause_invalidates_inflight_generation(self):
        controller=SubtitleCapture(lambda e:None,Path("unused"),Capture(),Engine)
        before=controller.generation
        controller.pause()
        self.assertGreater(controller.generation,before)
        self.assertTrue(controller.paused.is_set())
        controller.resume()
        self.assertFalse(controller.paused.is_set())


if __name__=="__main__":unittest.main()
