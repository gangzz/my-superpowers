"""Offline pronunciation only. Does not open any vocabulary notebook."""
import argparse
from pathlib import Path
import os
import re
import subprocess
import tempfile
import wave



def term(value):
    value = " ".join(value.split())
    if not re.fullmatch(r"[A-Za-z][A-Za-z '\-]{0,69}", value):
        raise argparse.ArgumentTypeError("仅接受简短的英文单词或短语")
    return value


def voice(word, out):
    out = out.expanduser().resolve()
    if not out.is_dir():
        raise ValueError("需要现有的音频输出目录")
    with tempfile.TemporaryDirectory(dir=out) as stage:
        raw = Path(stage) / "voice.aiff"
        wav = Path(stage) / "voice.wav"
        subprocess.run(["/usr/bin/say", "-v", "Samantha", "-r", "150", "-o", str(raw), word],
                       timeout=15, check=True)
        subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16", str(raw), str(wav)],
                       timeout=10, check=True)
        with wave.open(str(wav), "rb") as f:
            if f.getnframes() < f.getframerate() * 0.1 or not any(f.readframes(f.getnframes())):
                raise ValueError("语音为空")
        dest = out / ("-".join(word.lower().split()) + "-us.wav")
        os.replace(wav, dest)
        print(dest)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description="离线生成美式发音，不读写词本")
    cmd = p.add_subparsers(dest="action", required=True)
    audio = cmd.add_parser("audio")
    audio.add_argument("word", type=term)
    audio.add_argument("directory", type=Path)
    args = p.parse_args()
    voice(args.word, args.directory)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, wave.Error, EOFError) as error:
        raise SystemExit(f"未生成音频 ({type(error).__name__})")
