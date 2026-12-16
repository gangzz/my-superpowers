#!/usr/bin/env python3
"""Export verified local MinerU batches, resolving figures from matching PDF layouts."""
import argparse, hashlib, importlib.util, json, re, subprocess, sys, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
import pypdfium2 as pdfium
from urllib.parse import urlsplit
from runtime import environment

spec = importlib.util.spec_from_file_location('batches', Path(__file__).with_name('convert-batches.py'))
batches = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batches)


def load_pages(directory, total, sha):
    result = {}
    for file in sorted(directory.glob('batch-*.json')):
        match = re.fullmatch(r'batch-(\d+)-(\d+)\.json', file.name)
        if not match:
            continue
        pages = batches.pages_in(json.loads(file.read_text()), int(match[1]), int(match[2]), total, sha)
        for page, text in pages.items():
            if page in result and result[page] != text:
                raise ValueError(f'conflicting duplicate page {page}')
            result[page] = text
    return result


def safe_ast(markdown, assets):
    """Render untrusted OCR as data, never active HTML or arbitrary file requests."""
    result = subprocess.run(['pandoc', str(markdown), '--from=markdown-raw_html-raw_attribute-raw_tex', '--to=json'], capture_output=True, text=True, check=True)
    tree = json.loads(result.stdout)
    def walk(node):
        if isinstance(node, dict):
            kind = node.get('t')
            content = node.get('c', [])
            if kind in ('RawInline', 'RawBlock'):
                raise ValueError('raw executable content in OCR')
            if kind == 'Image':
                target = content[-1][0]
                if not re.fullmatch(r'images/p\d+-b\d+\.jpg', target) or not (assets.parent / target).is_file():
                    raise ValueError('unsafe image target in OCR AST')
            if kind == 'Link':
                target = content[-1][0]
                url = urlsplit(target)
                if not (target.startswith('#') or url.scheme.lower() in ('https', 'http', 'mailto')):
                    raise ValueError('unsafe/non-public link target in OCR AST')
            for value in node.values(): walk(value)
        elif isinstance(node, list):
            # Pandoc Attr: identifier, classes, key/value attributes. Drop event/style attrs.
            if len(node) == 3 and isinstance(node[0], str) and isinstance(node[1], list) and isinstance(node[2], list) and all(isinstance(v, str) for v in node[1]) and all(isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v) for v in node[2]):
                node[2] = []
            for value in node: walk(value)
    walk(tree)
    return json.dumps(tree)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path)
    ap.add_argument('batches', type=Path)
    ap.add_argument('output', type=Path, help='new output directory; never overwrite a previous deliverable')
    ap.add_argument('--title', required=True)
    ap.add_argument('--author', default='')
    ap.add_argument('--start', type=int, default=1)
    ap.add_argument('--end', type=int)
    ap.add_argument('--formats', nargs='+', choices=['epub', 'docx', 'html'], default=['epub'])
    ap.add_argument('--layout-dir', type=Path, help='override exact source SHA256/standard cache directory')
    args = ap.parse_args()
    source = args.source.resolve(strict=True)
    identity = json.loads((args.batches / 'source.json').read_text())
    sha = batches.digest(source)
    if sha != identity['source_sha256'] or identity.get('tier') != 'standard':
        raise ValueError('source hash/tier mismatch')
    doc = pdfium.PdfDocument(source)
    total = len(doc)
    if total != identity['pages']:
        raise ValueError('actual PDF count does not match checkpoint')
    end = args.end or total
    if not 1 <= args.start <= end <= total:
        raise ValueError('invalid requested range')
    texts = load_pages(args.batches, total, sha)
    missing = set(range(args.start, end + 1)) - set(texts)
    if missing:
        raise ValueError(f'missing OCR pages: {sorted(missing)}')
    out = args.output.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('output must be new or empty; keep existing deliverables unchanged')
    home = environment().get('MINERU_HOME')
    layout_dir = args.layout_dir
    if layout_dir is None and home:
        layout_dir = Path(home) / 'doclib/parsed' / sha[:2] / sha / 'standard'
    layouts = {}
    if layout_dir is not None:
        # The selected cache must belong to exactly this source, never a global glob.
        if layout_dir.parent.name != sha or layout_dir.name != 'standard':
            raise ValueError('layout directory must end in <source_sha256>/standard')
        for file in sorted(layout_dir.glob('*.json'), key=lambda f: f.stat().st_mtime):
            for page in json.loads(file.read_text()).get('pages', []):
                layouts[page['page_idx'] + 1] = page
    out.mkdir(parents=True, exist_ok=True)
    assets = out / 'images'
    assets.mkdir()
    sample = args.start != 1 or end != total
    intro = (f'本地 OCR {"样本" if sample else "全文"}；PDF 第 {args.start}—{end} 页，共 {total} 页。'
             '这是带图重排版，不是逐字校订版或原版逐像素复刻。原始 PDF 应保留以供核对。')
    rendered, flags, figures = [], [], []
    for number in range(args.start, end + 1):
        text = texts[number]
        layout = layouts.get(number, {})
        blocks = {block['index'] + 1: block for block in layout.get('blocks', [])}
        def crop_match(match):
            locator_sha, locator_page, index = match.group(2), int(match.group(3)), int(match.group(4))
            if not sha.startswith(locator_sha) or locator_page != number or index not in blocks:
                raise ValueError(f'unresolved or foreign image locator on page {number}')
            box = blocks[index].get('bbox')
            if not box or len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
                raise ValueError(f'unsupported image bbox on page {number}')
            page = doc[number - 1]
            bitmap = page.render(scale=2.5)
            im = bitmap.to_pil().copy()
            width, height = im.size
            image_path = assets / f'p{number:04}-b{index:03}.jpg'
            im.crop((int(box[0]*width), int(box[1]*height), int(box[2]*width), int(box[3]*height))).convert('RGB').save(image_path, quality=90)
            im.close(); bitmap.close(); page.close()
            relative = image_path.relative_to(out).as_posix()
            figures.append({'page': number, 'block': index, 'file': relative})
            return f'![{match.group(1)}]({relative})'
        text = re.sub(r'!\[([^\]]*)\]\(doc:([a-f0-9]+)/tier:standard/page:(\d+)/block:(\d+)\)', crop_match, text)
        if 'doc:' in text:
            raise ValueError(f'unresolved locator remains on page {number}')
        # Do not let unknown OCR resource references make Pandoc fetch URLs/local private files.
        for target in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', text):
            if not re.fullmatch(r'images/p\d+-b\d+\.jpg', target):
                raise ValueError(f'unsupported image reference on page {number}')
        if re.search(r'^\s*\[[^\]]+\]:', text, re.M) or re.search(r'!\[[^\]]*\](?!\()', text):
            raise ValueError(f'unsupported reference image/link definition on page {number}')
        if not text.strip():
            flags.append({'page': number, 'reason': 'blank OCR page: inspect source before accepting'})
        if len(blocks) and sum(b.get('type') in ('image', 'chart') for b in blocks.values()) >= 4:
            flags.append({'page': number, 'reason': 'complex illustrated layout: inspect reading order'})
        rendered.append(f'\n\n# PDF 第 {number} 页\n\n' + re.sub(r'^(#{1,5}) ', r'#\1 ', text, flags=re.M))
    markdown = out / 'document.md'
    markdown.write_text(intro + '\n' + ''.join(rendered))
    title = args.title + (f'（样本：PDF {args.start}—{end}页）' if sample else '')
    ast = safe_ast(markdown, assets)
    for format_ in args.formats:
        command = ['pandoc', '--from=json', '--resource-path', str(out),
                   '--metadata', 'title='+title, '--metadata', 'author='+args.author, '--metadata', 'lang=zh-CN',
                   '--toc', '--toc-depth=1', '--standalone', '-o', str(out / ('document.'+format_))]
        if format_ == 'html':
            command.extend(['--embed-resources'])
        subprocess.run(command, input=ast, text=True, check=True, cwd=out)
        if format_ in ('epub', 'docx'):
            with zipfile.ZipFile(out / ('document.'+format_)) as z:
                if z.testzip() is not None:
                    raise ValueError('invalid export ZIP')
                for name in z.namelist():
                    if name.endswith(('.xml', '.xhtml', '.opf')):
                        ET.fromstring(z.read(name))
                if format_ == 'epub':
                    embedded = sum(name.startswith('EPUB/media/') for name in z.namelist())
                    if embedded < len({f['file'] for f in figures}):
                        raise ValueError('EPUB image embedding incomplete')
    doc.close()
    report = {'source_sha256': sha, 'pages_total': total, 'range': [args.start, end], 'sample': sample,
              'figures': figures, 'flags': flags, 'formats': args.formats, 'verified': 'structure only; visual QA required'}
    (out / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({'output': str(out), 'pages': end-args.start+1, 'figures': len(figures), 'flags': len(flags)}, ensure_ascii=False))

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
