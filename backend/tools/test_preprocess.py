import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from preprocess_dataset import normalize, run


class PreprocessTests(unittest.TestCase):
    def test_crop_padding_and_tiny_island(self):
        image = Image.new('RGBA', (600, 600))
        draw = ImageDraw.Draw(image)
        draw.rectangle((200, 100, 399, 499), fill=(255, 0, 0, 255))
        draw.rectangle((5, 5, 6, 6), fill=(255, 0, 0, 255))
        normalized, flags, info = normalize(image)
        self.assertEqual(normalized.size, (512, 512))
        self.assertEqual(normalized.mode, 'RGB')
        self.assertIn('alpha_speckles_removed', flags)
        self.assertGreater(info['crop_box'][0], 150)
        self.assertEqual(normalized.getpixel((0, 0)), (245, 245, 245))

    def test_empty_and_opaque(self):
        with self.assertRaisesRegex(ValueError, 'empty_alpha'):
            normalize(Image.new('RGBA', (200, 200)))
        _, flags, _ = normalize(Image.new('RGB', (300, 400), 'blue'))
        self.assertIn('opaque_background_not_removed', flags)

    def test_manifest_duplicates_invalid_and_original_preserved(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
            root = Path(folder)
            source = root / 'source'
            category = source / 'top'
            category.mkdir(parents=True)
            image = Image.new('RGBA', (300, 400))
            ImageDraw.Draw(image).rectangle((30, 30, 270, 370), fill='blue')
            for name in ('one', 'two'):
                image.save(category / f'{name}.png')
                (category / f'{name}.json').write_text(json.dumps({'category': 'top', 'goods_no': 1}))
            (category / 'broken.png').write_bytes(b'broken')
            originals = {p: p.read_bytes() for p in category.iterdir()}
            output = root / 'output'
            with contextlib.redirect_stdout(io.StringIO()):
                summary = run(source, output)
            self.assertEqual(summary['statuses']['excluded_invalid'], 1)
            self.assertEqual(summary['statuses']['excluded_duplicate'], 1)
            self.assertTrue((output / 'review.csv').exists())
            self.assertTrue((output / 'previews/comparison_001.jpg').exists())
            self.assertTrue(all(p.read_bytes() == data for p, data in originals.items()))
            with self.assertRaises(ValueError):
                run(source, output)
            with self.assertRaises(ValueError):
                run(source, source / 'nested')


if __name__ == '__main__':
    unittest.main()
