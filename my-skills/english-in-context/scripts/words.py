"""Small private vocabulary notebook. No network, no transcript collection."""
import argparse
from datetime import date, datetime
from pathlib import Path
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import wave
from zoneinfo import ZoneInfo

ROOT = Path.home() / ".local" / "share" / "english-in-context"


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
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path, default=ROOT, help="独立测试目录")
    cmd = p.add_subparsers(dest="action", required=True)
    for action in ("learn", "known", "remove", "get", "audio"):
        a = cmd.add_parser(action)
        a.add_argument("word", type=term)
        if action == "learn":
            a.add_argument("meaning")
            a.add_argument("example")
        if action == "audio":
            a.add_argument("directory", type=Path)
    a = cmd.add_parser("review")
    a.add_argument("--date", type=date.fromisoformat)
    a.add_argument("--limit", type=int, choices=range(1, 11), default=3)
    args = p.parse_args()
    op = args.action
    if op == "audio":
        return voice(args.word, args.directory)
    path = args.home / "words.sqlite3"
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    if op in ("get", "review") and not path.exists():
        print("[]")
        return
    if op in ("learn", "known"):
        args.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(path, timeout=10)
        db.execute("""CREATE TABLE IF NOT EXISTS words (
          word TEXT PRIMARY KEY COLLATE NOCASE, meaning TEXT, example TEXT,
          state TEXT NOT NULL, last_asked TEXT, first_asked TEXT)""")
    elif op == "remove" and not path.exists():
        print("0")
        return
    else:
        db = sqlite3.connect(path.resolve().as_uri() + ("?mode=rw" if op == "remove" else "?mode=ro"), uri=True)
    db.row_factory = sqlite3.Row
    with db:
        if op == "learn":
            if any(not x.strip() or len(x) > limit or any(c in x for c in "\r\n\t")
                   for x, limit in [(args.meaning, 60), (args.example, 180)]):
                raise ValueError("请只保留简短释义和脱敏例句")
            db.execute("""INSERT INTO words VALUES(?,?,?,'learning',?,?)
              ON CONFLICT(word) DO UPDATE SET state='learning', meaning=excluded.meaning,
              example=excluded.example, last_asked=excluded.last_asked,
              first_asked=coalesce(words.first_asked,excluded.first_asked)""",
                       (args.word, args.meaning, args.example, today, today))
        elif op == "known":
            db.execute("""INSERT INTO words(word,state) VALUES(?,'known')
              ON CONFLICT(word) DO UPDATE SET state='known'""", (args.word,))
        elif op == "remove":
            deleted = db.execute("DELETE FROM words WHERE word=?", (args.word,)).rowcount
        elif op == "get":
            rows = db.execute("SELECT * FROM words WHERE word=?", (args.word,)).fetchall()
        elif op == "review":
            day = args.date.isoformat() if args.date else None
            rows = db.execute("""SELECT word,meaning,example,last_asked FROM words
              WHERE state='learning' AND (? IS NULL OR last_asked=?)
              ORDER BY last_asked DESC,rowid DESC LIMIT ?""", (day, day, args.limit)).fetchall()
    db.close()
    if op in ("get", "review"):
        print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
    else:
        print(deleted if op == "remove" else "ok")


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError, wave.Error, EOFError) as error:
        raise SystemExit(f"未完成操作 ({type(error).__name__})")
