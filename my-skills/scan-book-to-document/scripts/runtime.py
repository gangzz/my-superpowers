#!/usr/bin/env python3
"""Resolve local dependencies without modifying or downloading them."""
import json, os, shutil, subprocess, sys
from pathlib import Path


def configuration():
    path = Path(os.environ.get('SCAN_BOOK_CONFIG', '~/.config/scan-book-to-document/runtime.json')).expanduser()
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError('Runtime configuration must be a JSON object')
    return data


def executable():
    data = configuration()
    value = os.environ.get('SCAN_BOOK_MINERU') or data.get('mineru') or shutil.which('mineru')
    if not value:
        raise RuntimeError('MinerU not configured. See references/runtime.md; no automatic install.')
    path = Path(value).expanduser().resolve()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RuntimeError(f'MinerU executable is unavailable: {path}')
    return path


def environment():
    data = configuration()
    env = os.environ.copy()
    for key in ('MINERU_HOME', 'HF_HOME', 'MODELSCOPE_CACHE'):
        if key not in env and data.get(key):
            env[key] = str(Path(data[key]).expanduser().resolve())
    env.update(MINERU_TELEMETRY_DISABLED='1', TOKENIZERS_PARALLELISM='false')
    env.setdefault('OMP_NUM_THREADS', '4')
    return env


def run(args, **kwargs):
    return subprocess.run([str(executable()), *args], env=environment(), **kwargs)


def main():
    args = sys.argv[1:]
    if not args or args == ['check']:
        p = run(['--version'], capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(p.stderr or p.stdout)
        import re
        version = re.search(r'\b(\d+)\.(\d+)\.(\d+)\b', p.stdout + p.stderr)
        if not version or version.group(1) != '4':
            raise RuntimeError(f'Expected MinerU 4.x, found: {p.stdout.strip()}')
        pandoc = shutil.which('pandoc')
        if not pandoc:
            raise RuntimeError('Pandoc not found. OCR works separately; EPUB/Word export requires Pandoc.')
        print(json.dumps({'mineru': str(executable()), 'version': version.group(0), 'pandoc': pandoc,
                          'MINERU_HOME': environment().get('MINERU_HOME'), 'telemetry_disabled': True}, ensure_ascii=False))
    elif args[0] == 'python':
        python = executable().parent / 'python'
        if not python.is_file():
            raise RuntimeError('Python next to MinerU unavailable; use the owning environment Python explicitly.')
        os.execve(str(python), [str(python), *args[1:]], environment())
    else:
        os.execve(str(executable()), [str(executable()), *args], environment())

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
