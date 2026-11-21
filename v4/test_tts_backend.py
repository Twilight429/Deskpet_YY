from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

import tts_backend as backend


class Pipeline:
    def __init__(self,kind="tone"):
        self.kind=kind;self.inputs=None
    def run(self,inputs):
        self.inputs=inputs
        x=(np.sin(np.linspace(0,600,48000))*9000).astype(np.int16)
        if self.kind=="zero":x[:]=0
        yield 48000,x
        if self.kind=="raise":raise RuntimeError("inference failed after a partial result")
        if self.kind=="mismatch":yield 32000,x
    def stop(self):pass


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="tts-test-",dir=Path(__file__).resolve().parent)
        self.base=Path(self.temp.name)
        self.patch=patch.object(backend,"BASE",self.base);self.patch.start()
        voice = self.base / "voice"
        voice_patch = patch.object(backend, "VOICE", voice)
        voice_patch.start()
        self.addCleanup(voice_patch.stop)
        reference = voice / "reference_audios" / "测试参考音频.wav"
        reference.parent.mkdir(parents=True)
        with wave.open(str(reference), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 1600)
        self.engine=backend.YangyangTTS();self.engine.pipeline=Pipeline();self.engine.device_label="unit-test"
    def tearDown(self):
        self.patch.stop()
        if not self.base.resolve().is_relative_to(Path(__file__).resolve().parent):raise RuntimeError("Unexpected test path")
        self.temp.cleanup()
    def test_reject_empty_and_punctuation(self):
        for value in ("", "  ", "……？！", "a"*501):
            with self.subTest(value=value[:12]),self.assertRaises(ValueError):backend.validate_text(value)
    def test_reject_unverified_english_path(self):
        with self.assertRaises(ValueError):backend.validate_text("你好 GPT")
    def test_keep_chinese_and_numbers(self):self.assertEqual(backend.validate_text("  今天是第3天。 "),"今天是第3天。")
    def test_bad_parameters(self):
        for options in ({"speed":float("nan")},{"speed":2},{"steps":99},{"seed":-2}):
            with self.subTest(options=options),self.assertRaises(ValueError):self.engine.synthesize("你好。",**options)
    def test_wav_and_metadata_are_written(self):
        result=self.engine.synthesize("你好，这是测试。",speed=.9,steps=32)
        self.assertTrue(Path(result.path).is_file());self.assertTrue(Path(result.path).with_suffix(".json").is_file())
        self.assertEqual(result.sample_rate,48000);self.assertEqual(result.seconds,1)
        self.assertEqual(self.engine.pipeline.inputs["speed_factor"],.9)
        self.assertEqual(self.engine.pipeline.inputs["sample_steps"],32)
    def test_silence_not_published(self):
        self.engine.pipeline=Pipeline("zero")
        with self.assertRaises(RuntimeError):self.engine.synthesize("你好。")
        self.assertFalse((self.base/"outputs").exists())
    def test_late_error_cannot_publish_partial_audio(self):
        self.engine.pipeline=Pipeline("raise")
        with self.assertRaises(RuntimeError):self.engine.synthesize("你好。")
        self.assertFalse((self.base/"outputs").exists())
    def test_sample_rate_mismatch_not_published(self):
        self.engine.pipeline=Pipeline("mismatch")
        with self.assertRaises(RuntimeError):self.engine.synthesize("你好。")
        self.assertFalse((self.base/"outputs").exists())
    def test_prevents_concurrent_inference(self):
        self.engine._lock.acquire()
        try:
            with self.assertRaises(ValueError):self.engine.synthesize("你好。")
        finally:self.engine._lock.release()
    def test_cancel_discards_generated_audio(self):
        engine=self.engine
        class CancellingPipeline(Pipeline):
            def run(self,inputs):
                engine._cancel.set()
                yield 48000,np.ones(48000,dtype=np.int16)
        engine.pipeline=CancellingPipeline()
        with self.assertRaises(InterruptedError):engine.synthesize("你好。")
        self.assertFalse((self.base/"outputs").exists())


if __name__=="__main__":unittest.main(verbosity=2)
