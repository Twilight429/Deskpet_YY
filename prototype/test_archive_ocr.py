import importlib.util
import tempfile
import unittest
from pathlib import Path
from PIL import Image

spec = importlib.util.spec_from_file_location('archive', Path(__file__).resolve().parents[1] / 'tools' / 'ocr_wiki_archives.py')
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)

class FakeEngine:
    def __init__(self): self.calls = 0
    def recognize(self, im):
        self.calls += 1
        return {'line_details': [{'text': '重复', 'box': [5, 10, 30, 10]}]}

class ArchiveTests(unittest.TestCase):
    def test_geometry_and_repeated_text(self):
        def line(text, y): return {'text': text, 'box': [10, y, 100, 20]}
        tiles = [{'index': 0, 'top': 0, 'bottom': 2000, 'lines': [line('重复', 100), line('重叠', 1850)]},
                 {'index': 1, 'top': 1800, 'bottom': 3800, 'lines': [line('识别差异', 1851), line('重复', 2500)]}]
        self.assertEqual([x['text'] for x in a.merge_tile_lines(tiles)], ['重复', '重叠', '重复'])
    def test_resume_and_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); path = root / 'source.png'; Image.new('RGB', (100, 2100)).save(path)
            image = {'name':'x', 'path':str(path), 'url':'https://example.test/image', 'sha256':a.sha256(path), 'width':100, 'height':2100}
            page = {'title':'x', 'url':'https://example.test/page'}; engine = FakeEngine()
            result, skipped = a.process_image(engine, page, image, root / 'out')
            self.assertFalse(skipped); self.assertEqual(engine.calls, 2)
            self.assertFalse(result['reviewed']); self.assertFalse(result['eligible_for_model'])
            _, skipped = a.process_image(engine, page, image, root / 'out')
            self.assertTrue(skipped); self.assertEqual(engine.calls, 2)
            Image.new('RGB', (100, 2100), 'red').save(path)
            with self.assertRaises(ValueError): a.process_image(engine, page, image, root / 'out')
            image['sha256'] = a.sha256(path)
            _, skipped = a.process_image(engine, page, image, root / 'out')
            self.assertFalse(skipped); self.assertEqual(engine.calls, 4)

if __name__ == '__main__': unittest.main()
