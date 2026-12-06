"""Record every changing phrase (speech.data_phrases) with Piper into audio/*.mp3.

Needs piper-tts and ffmpeg:
  python -m venv /tmp/piper && /tmp/piper/bin/pip install piper-tts
  /tmp/piper/bin/python tools/make_clips.py path/to/en_US-joe-medium.onnx
Voice files: https://huggingface.co/rhasspy/piper-voices (en/en_US/joe/medium).
"""
import os
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from piper_tts import PiperVoice, SynthesisConfig  # noqa: E402

from gsp import speech  # noqa: E402

LENGTH_SCALE = 0.9  # <1 = faster


def main(model, out_dir="audio"):
    voice = PiperVoice.load(model)
    cfg = SynthesisConfig(length_scale=LENGTH_SCALE)
    os.makedirs(out_dir, exist_ok=True)
    wanted = {speech.clip_name(t): t for t in speech.data_phrases()}
    for old in os.listdir(out_dir):
        if old.endswith(".mp3") and old not in wanted:
            os.remove(os.path.join(out_dir, old))
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in wanted.items():
            wav = os.path.join(tmp, "clip.wav")
            with wave.open(wav, "wb") as w:
                voice.synthesize_wav(text, w, syn_config=cfg)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-ac", "1", "-ar", "22050",
                            "-b:a", "40k", os.path.join(out_dir, name)], check=True)
    print(f"{len(wanted)} clips in {out_dir}/")


if __name__ == "__main__":
    main(*sys.argv[1:])
