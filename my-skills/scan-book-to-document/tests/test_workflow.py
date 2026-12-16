"""Synthetic tests; no OCR model calls, private books, or network access."""
import importlib.util, json, os, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import pypdfium2 as pdfium

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('batches', SCRIPTS / 'convert-batches.py')
batches = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batches)
import runtime


def response(text, sha="test"):
    common = {"sha256": sha, "tier": "standard"}
    return {'parse': {**common, 'status': 'done'}, 'content': {**common, 'truncated': False, 'content': text}}


class Workflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / 'book.pdf'
        doc = pdfium.PdfDocument.new()
        doc.new_page(200, 300).close()
        doc.new_page(200, 300).close()
        doc.save(self.pdf); doc.close()
        self.ocr = self.root / 'ocr'; self.ocr.mkdir()
        self.sha = batches.digest(self.pdf)
        self.identity = {'source_sha256': self.sha, 'pages': 2, 'tier': 'standard'}
        (self.ocr / 'source.json').write_text(json.dumps(self.identity))

    def test_complete_and_missing_pages(self):
        d = response('<!-- page 1 of 2 -->\nHello\n<!-- page 2 of 2 -->\nWorld')
        self.assertEqual(set(batches.pages_in(d, 1, 2, 2, "test")), {1, 2})
        with self.assertRaises(ValueError): batches.pages_in(d, 1, 1, 2, "test")
        d['content']['truncated'] = True
        with self.assertRaises(ValueError): batches.pages_in(d, 1, 2, 2, "test")

    def test_foreign_checkpoint_rejected(self):
        d = response('<!-- page 1 of 2 -->\nA', 'foreign')
        with self.assertRaisesRegex(ValueError, 'hash/tier'):
            batches.pages_in(d, 1, 1, 2, self.sha)

    def test_wrong_total_and_duplicate(self):
        for text in ['<!-- page 1 of 3 -->\nA', '<!-- page 1 of 2 -->\nA<!-- page 1 of 2 -->\nB']:
            with self.assertRaises(ValueError): batches.pages_in(response(text), 1, 1, 2, "test")

    def test_resume_without_running_ocr(self):
        (self.ocr / 'batch-001-002.json').write_text(json.dumps(response('<!-- page 1 of 2 -->\nA<!-- page 2 of 2 -->\nB', self.sha)))
        with patch.object(sys, 'argv', ['convert', str(self.pdf), str(self.ocr), '--pages', '2']), patch.object(batches, 'run', side_effect=AssertionError('OCR should not run')):
            batches.main()

    def test_symlink_output_cannot_overwrite_source(self):
        before = self.pdf.read_bytes()
        (self.ocr / 'batch-001-002.md').symlink_to(self.pdf)
        with patch.object(sys, 'argv', ['convert', str(self.pdf), str(self.ocr), '--pages', '2']):
            with self.assertRaisesRegex(ValueError, 'symlink'): batches.main()
        self.assertEqual(self.pdf.read_bytes(), before)

    def test_wrong_source_rejected(self):
        self.identity['source_sha256'] = '0' * 64
        (self.ocr / 'source.json').write_text(json.dumps(self.identity))
        with patch.object(sys, 'argv', ['convert', str(self.pdf), str(self.ocr), '--pages', '2']):
            with self.assertRaisesRegex(ValueError, 'another source'): batches.main()

    def test_actual_page_count_rejected(self):
        with patch.object(sys, 'argv', ['convert', str(self.pdf), str(self.ocr), '--pages', '3']):
            with self.assertRaisesRegex(ValueError, 'actual PDF'): batches.main()

    def test_successful_batch_and_resume(self):
        data = response('<!-- page 1 of 2 -->\nA<!-- page 2 of 2 -->\nB', self.sha)
        proc = subprocess.CompletedProcess([], 0, json.dumps(data), '')
        with patch.object(sys, 'argv', ['convert', str(self.pdf), str(self.ocr), '--pages', '2']), patch.object(batches, 'run', return_value=proc) as run:
            batches.main()
            self.assertEqual(run.call_count, 1)
            self.assertIn('standard', run.call_args.args[0])
        self.assertTrue((self.ocr / 'batch-001-002.md').exists())

    def export(self, text, name='export'):
        (self.ocr / 'batch-001-001.json').write_text(json.dumps(response('<!-- page 1 of 2 -->\n' + text, self.sha)))
        return subprocess.run([sys.executable, str(SCRIPTS / 'export-document.py'), str(self.pdf), str(self.ocr), str(self.root / name), '--title', 'Synthetic', '--start', '1', '--end', '1', '--formats', 'epub', 'html', 'docx'], capture_output=True, text=True)

    def test_export_sample_and_prevent_overwrite(self):
        p = self.export('Hello **world**.')
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads((self.root / 'export/verification.json').read_text())
        self.assertTrue(result['sample'])
        with zipfile.ZipFile(self.root / 'export/document.epub') as z:
            self.assertIsNone(z.testzip())
            self.assertIn('样本', z.read('EPUB/content.opf').decode())
        self.assertNotEqual(self.export('replacement').returncode, 0)

    def test_external_image_and_missing_locator_fail_closed(self):
        for i, text in enumerate(['![x](https://example.com/tracker.png)', '![x](file:///private/a.png)', '![x](doc:aaaaaaa/tier:standard/page:1/block:2)', '![x][reference]\n[reference]: /tmp/private.png']):
            self.assertNotEqual(self.export(text, f'bad{i}').returncode, 0)

    def test_active_markup_is_inert(self):
        p = self.export('`<script>alert(1)</script>`{=html}\n\n[x]{onclick="alert(1)"}')
        self.assertEqual(p.returncode, 0, p.stderr)
        html = (self.root / 'export/document.html').read_text()
        self.assertNotIn('<script>', html)
        self.assertNotIn('onclick=', html)

    def test_javascript_link_rejected(self):
        self.assertNotEqual(self.export('[x](javascript:alert%281%29)').returncode, 0)

    def test_runtime_configuration_is_cwd_independent(self):
        config = self.root / 'runtime.json'
        config.write_text(json.dumps({'mineru': '/bin/echo', 'MINERU_HOME': str(self.root / 'cache')}))
        with patch.dict(os.environ, {'SCAN_BOOK_CONFIG': str(config), 'SCAN_BOOK_MINERU': '/bin/echo'}):
            self.assertEqual(runtime.executable(), Path('/bin/echo').resolve())
            self.assertEqual(runtime.environment()['MINERU_TELEMETRY_DISABLED'], '1')

if __name__ == '__main__': unittest.main()
