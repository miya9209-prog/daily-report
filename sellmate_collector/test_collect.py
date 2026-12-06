import tempfile
import unittest
from pathlib import Path
from collect import DATASETS, intake


class CollectorTests(unittest.TestCase):
    def test_missing_is_not_success(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run, report = intake(root, root / 'archive')
            self.assertEqual(report['status'], 'incomplete')
            self.assertTrue((run / 'manifest.json').exists())

    def test_all_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in DATASETS:
                (root / (name + '.csv')).write_text('code,qty\n001,3\n', encoding='utf-8')
            run, report = intake(root, root / 'archive')
            self.assertEqual(report['status'], 'received_unverified')
            self.assertEqual(report['datasets']['stock']['rows'], 1)
            self.assertTrue((root / 'stock.csv').exists())
            self.assertEqual((run / 'stock.csv').read_bytes(), (root / 'stock.csv').read_bytes())


if __name__ == '__main__':
    unittest.main()
