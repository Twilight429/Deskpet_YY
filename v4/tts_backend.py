"""Local GPT-SoVITS v4 adapter; reusable by the desktop pet and audition UI."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
import uuid
import wave

BASE = Path(__file__).resolve().parent
RUNTIME = BASE / "runtime"
REPOSITORY = RUNTIME / "GPT-SoVITS"
PRETRAINED = REPOSITORY / "GPT_SoVITS" / "pretrained_models"
VOICE = BASE / "秧秧_ZH"
GPT_WEIGHTS = VOICE / "秧秧_ZH-e10.ckpt"
SOVITS_WEIGHTS = VOICE / "秧秧_ZH_e10_s510_l32.pth"
DEFAULT_TEXT = "漂泊者，我在这里。今天想从哪里说起？不用着急，我们慢慢来。"


@dataclass(frozen=True)
class AudioResult:
    path: str
    sample_rate: int
    seconds: float
    elapsed: float
    device: str
    text: str
    speed: float
    steps: int
    seed: int


def reference_audio():
    files = sorted((VOICE / "reference_audios").rglob("*.wav"))
    if not files:
        raise FileNotFoundError("缺少秧秧参考语音，请检查 reference_audios 文件夹。")
    return files[0]


def reference_text(path=None):
    return re.sub(r"^【[^】]*】", "", (path or reference_audio()).stem).strip()


def validate_text(text):
    text = text.strip()
    if not text:
        raise ValueError("先输入一段想让秧秧说的话。")
    if len(text) > 500:
        raise ValueError("单次最多 500 字，建议先用一两句话试听。")
    if not re.search(r"[\u3400-\u9fffA-Za-z0-9]", text):
        raise ValueError("请输入文字，不能只包含标点或表情。")
    # This voice's verified path is Chinese; do not silently pretend multilingual support.
    if re.search(r"[A-Za-z]", text):
        raise ValueError("当前先验证纯中文通路，请将英文单词改写成中文后再试。")
    return text


def preflight():
    required = [
        GPT_WEIGHTS, SOVITS_WEIGHTS,
        REPOSITORY / "GPT_SoVITS" / "TTS_infer_pack" / "TTS.py",
        PRETRAINED / "chinese-hubert-base" / "config.json",
        PRETRAINED / "chinese-hubert-base" / "pytorch_model.bin",
        PRETRAINED / "chinese-roberta-wwm-ext-large" / "config.json",
        PRETRAINED / "chinese-roberta-wwm-ext-large" / "pytorch_model.bin",
        PRETRAINED / "chinese-roberta-wwm-ext-large" / "tokenizer.json",
        PRETRAINED / "gsv-v4-pretrained" / "s2Gv4.pth",
        PRETRAINED / "gsv-v4-pretrained" / "vocoder.pth",
        REPOSITORY / "GPT_SoVITS" / "text" / "G2PWModel" / "g2pW.onnx",
    ]
    missing = [str(p.relative_to(BASE)) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError("语音运行文件尚未齐备：\n" + "\n".join(missing))
    ref = reference_audio()
    with wave.open(str(ref), "rb") as wav:
        seconds = wav.getnframes() / wav.getframerate()
    if not 3 <= seconds <= 10:
        raise ValueError("参考语音需要在 3 至 10 秒之间。")
    return {"reference": str(ref), "reference_text": reference_text(ref), "reference_seconds": seconds,
            "gpt_weights": str(GPT_WEIGHTS), "sovits_weights": str(SOVITS_WEIGHTS)}


class YangyangTTS:
    def __init__(self):
        self.pipeline = None
        self.device_label = "未加载"
        self.device = None
        self._lock = threading.Lock()
        self._cancel = threading.Event()

    @property
    def loaded(self):return self.pipeline is not None

    def load(self, progress=lambda _: None):
        if self.pipeline is not None:return
        info = preflight()
        progress("检查模型文件与参考语音")
        for key, value in {
            "HF_HOME": RUNTIME / "cache" / "huggingface",
            "TORCH_HOME": RUNTIME / "cache" / "torch",
            "NUMBA_CACHE_DIR": RUNTIME / "cache" / "numba",
            "MPLCONFIGDIR": RUNTIME / "cache" / "matplotlib",
        }.items():
            Path(value).mkdir(parents=True, exist_ok=True)
            os.environ[key] = str(value)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["version"] = "v4"
        os.environ["language"] = "zh_CN"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        os.environ.setdefault("OMP_NUM_THREADS", "4")
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
        os.environ.setdefault("MKL_NUM_THREADS", "4")
        progress("加载 GPU 推理组件")
        import imageio_ffmpeg
        bin_dir = RUNTIME / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg = bin_dir / "ffmpeg.exe"
        if not ffmpeg.exists():shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), ffmpeg)
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
        os.chdir(REPOSITORY)
        for path in (REPOSITORY, REPOSITORY / "GPT_SoVITS"):
            if str(path) not in sys.path:sys.path.insert(0, str(path))
        # Initialize NumPy before torch._C loads it from inside a native DLL.
        # On Windows this avoids nested native-library initialization stalls
        # when the interpreter is launched with redirected stdio.
        import numpy
        import torch
        torch.set_num_threads(4)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.device_label = torch.cuda.get_device_name(0) if self.device == "cuda" else "CPU"
        progress("加载秧秧声线 · " + self.device_label)
        from TTS_infer_pack.TTS import TTS, TTS_Config
        custom = {"device": self.device, "is_half": self.device == "cuda", "version": "v4",
                  "t2s_weights_path": str(GPT_WEIGHTS), "vits_weights_path": str(SOVITS_WEIGHTS),
                  "bert_base_path": str(PRETRAINED / "chinese-roberta-wwm-ext-large"),
                  "cnhuhbert_base_path": str(PRETRAINED / "chinese-hubert-base")}
        config = TTS_Config({"version": "v4", "custom": custom})
        pipeline = TTS(config)
        self.pipeline = pipeline
        progress("模型已就绪 · 可以生成语音")
        return info

    def cancel(self):
        self._cancel.set()
        if self.pipeline is not None:self.pipeline.stop()

    def synthesize(self, text, speed=1.0, steps=16, seed=12345, progress=lambda _: None,
                   output_dir=None, save_metadata=True):
        text = validate_text(text)
        speed = float(speed); steps = int(steps); seed = int(seed)
        if not math.isfinite(speed) or not .7 <= speed <= 1.3:raise ValueError("语速需要在 0.7 至 1.3 之间。")
        if steps not in (4, 8, 16, 32):raise ValueError("采样步数需要为 4、8、16 或 32。")
        if not -1 <= seed < 2**32:raise ValueError("随机种子超出范围。")
        if not self._lock.acquire(blocking=False):raise ValueError("上一段语音尚未完成，请稍候。")
        self._cancel.clear()
        try:
            self.load(progress)
            if self._cancel.is_set():raise InterruptedError("本次生成已取消。")
            import numpy as np
            import soundfile as sf
            started = time.perf_counter()
            progress("正在生成语音 · 首次运行会稍慢")
            inputs = {"text": text, "text_lang": "all_zh", "ref_audio_path": str(reference_audio()),
                      "prompt_text": reference_text(), "prompt_lang": "all_zh",
                      "top_k": 5, "top_p": 1.0, "temperature": 1.0,
                      "text_split_method": "cut5", "batch_size": 1,
                      "split_bucket": False, "return_fragment": False, "speed_factor": speed,
                      "fragment_interval": .3, "seed": seed, "parallel_infer": False,
                      "repetition_penalty": 1.35, "sample_steps": steps, "super_sampling": False}
            pieces = []; sample_rate = None
            # Exhaust the generator so upstream errors cannot publish a silence placeholder.
            for sr, audio in self.pipeline.run(inputs):
                if self._cancel.is_set():raise InterruptedError("本次生成已取消。")
                if sample_rate is not None and sr != sample_rate:raise RuntimeError("音频片段的采样率不一致。")
                sample_rate = int(sr)
                pieces.append(np.asarray(audio))
            if self._cancel.is_set():raise InterruptedError("本次生成已取消。")
            if not pieces:raise RuntimeError("模型没有返回音频，请查看本地日志。")
            audio = np.concatenate(pieces)
            if audio.ndim != 1 or not np.isfinite(audio).all() or len(audio) < sample_rate/4:
                raise RuntimeError("模型返回的音频无效，没有保存结果。")
            if float(np.max(np.abs(audio.astype(np.float32)))) == 0:
                raise RuntimeError("模型返回了静音，没有保存结果。")
            output_dir = Path(output_dir) if output_dir is not None else BASE / "outputs"
            output_dir.mkdir(parents=True,exist_ok=True)
            name = datetime.now().strftime("yangyang_%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
            output = output_dir / (name + ".wav")
            temp = output.with_suffix(".part")
            sf.write(str(temp), audio, sample_rate, format="WAV", subtype="PCM_16")
            temp.replace(output)
            result = AudioResult(str(output), sample_rate, len(audio)/sample_rate, time.perf_counter()-started,
                                 self.device_label, text, speed, steps, seed)
            if save_metadata:
                output.with_suffix(".json").write_text(json.dumps(asdict(result), ensure_ascii=False, indent=2), encoding="utf-8")
            progress("生成完成")
            return result
        finally:
            self._lock.release()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--steps", type=int, default=16)
    args = parser.parse_args()
    result = YangyangTTS().synthesize(args.text, args.speed, args.steps, progress=lambda s:print(s, flush=True))
    print("RESULT_JSON="+json.dumps(asdict(result), ensure_ascii=False), flush=True)
