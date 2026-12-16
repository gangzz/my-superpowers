#!/usr/bin/env python3
"""Serial local OCR with source-bound, validated resume checkpoints."""
import argparse, hashlib, json, os, re, sys, tempfile, time
from pathlib import Path
from runtime import run


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def pages_in(data, start, end, total, expected_sha):
    for section in ("parse", "content"):
        if data.get(section, {}).get("sha256") != expected_sha or data.get(section, {}).get("tier") != "standard":
            raise ValueError("batch source hash/tier mismatch")
    if data.get('parse', {}).get('status') != 'done':
        raise ValueError('parse is not done')
    content = data.get('content', {})
    if content.get('truncated') is not False or not isinstance(content.get('content'), str):
        raise ValueError('missing or truncated content')
    parts = re.split(r'<!-- page (\d+) of (\d+) -->', content['content'])
    pages = {}
    for i in range(1, len(parts), 3):
        page, count = int(parts[i]), int(parts[i + 1])
        if count != total or page in pages:
            raise ValueError('page total mismatch or duplicate page')
        pages[page] = parts[i + 2].strip()
    if set(pages) != set(range(start, end + 1)):
        raise ValueError('missing or unexpected pages; do not mark the batch complete')
    return pages


def atomic_write(path, text):
    if path.is_symlink():
        raise ValueError(f'refusing symlink output: {path.name}')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.scan-book-', delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(text)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--pages', required=True, type=int, help='verified full PDF page count')
    ap.add_argument('--start', default=1, type=int)
    ap.add_argument('--end', type=int, help='sample end; omit for explicitly requested full book')
    ap.add_argument('--batch-size', default=10, type=int)
    args = ap.parse_args()
    end = args.end or args.pages
    if not (1 <= args.start <= end <= args.pages and 1 <= args.batch_size <= 10):
        ap.error('invalid page range or batch size (1–10)')
    source = args.source.resolve(strict=True)
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(source) as pdf:
        if len(pdf) != args.pages:
            raise ValueError('actual PDF page count does not match --pages')
    if args.output.is_symlink():
        raise ValueError('output directory must not be a symlink')
    out = args.output.resolve()
    if source.is_relative_to(out):
        raise ValueError('source must be outside the OCR output directory')
    out.mkdir(parents=True, exist_ok=True)
    if any(entry.is_symlink() for entry in out.iterdir()):
        raise ValueError('symlink found in output directory; refusing unsafe resume')
    meta = out / 'source.json'
    identity = {'source_sha256': digest(source), 'source_name': source.name, 'pages': args.pages, 'tier': 'standard'}
    if meta.exists():
        saved = json.loads(meta.read_text())
        if any(saved.get(k) != identity[k] for k in ('source_sha256', 'pages', 'tier')):
            raise ValueError('checkpoint belongs to another source/version; choose a new output directory')
    elif any(out.iterdir()):
        raise ValueError('unbound/nonempty output directory; choose a new directory')
    else:
        atomic_write(meta, json.dumps(identity, ensure_ascii=False, indent=2))
    for start in range(args.start, end + 1, args.batch_size):
        stop = min(start + args.batch_size - 1, end)
        path = out / f'batch-{start:03}-{stop:03}.json'
        if path.exists():
            try:
                pages_in(json.loads(path.read_text()), start, stop, args.pages, identity["source_sha256"])
                print('REUSE', start, stop, flush=True)
                continue
            except (ValueError, KeyError, TypeError):
                pass
        for attempt in range(3):
            proc = run(['parse', str(source), '--pages', f'{start}-{stop}', '--tier', 'standard',
                        '--wait', '300', '--limit', '200000', '--json'], capture_output=True, text=True)
            try:
                data = json.loads(proc.stdout)
                if proc.returncode:
                    raise ValueError(f'MinerU exit {proc.returncode}')
                pages_in(data, start, stop, args.pages, identity["source_sha256"])
            except (ValueError, KeyError, TypeError) as exc:
                atomic_write(out / f'failed-{start:03}-{stop:03}-{attempt+1}.txt', proc.stdout + '\n' + proc.stderr)
                if attempt == 2:
                    raise RuntimeError(f'Stopped at {start}-{stop}: {exc}') from exc
                time.sleep(3)
                continue
            atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))
            atomic_write(out / f'batch-{start:03}-{stop:03}.md', data['content']['content'])
            print('DONE', start, stop, flush=True)
            break
    print('RANGE_DONE', args.start, end)

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
