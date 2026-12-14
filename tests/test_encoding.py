"""Strict UTF-8 and French text regression guard for tracked source files."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncodingTests(unittest.TestCase):
    def test_unicode(self):
        if (ROOT / '.git').exists():
            paths = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
        else:
            paths = [str(p.relative_to(ROOT)) for p in ROOT.rglob('*')
                     if p.is_file() and not any(part in {'dist','build','__pycache__','wheelhouse'}
                     or part.startswith('.venv') for part in p.relative_to(ROOT).parts)]
        for path in filter(None, paths):
            if Path(path).suffix.lower() not in {'.ps1','.py','.sh','.ino','.cs','.h','.md','.txt','.json','.yml','.config'}:
                continue
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding='utf-8-sig')
                self.assertNotRegex(text, r'\ufffd|\u00c3[\x80-\xbf]|\u00c2[\x80-\xbf]|\u00e2\u20ac')
        for path in ('README.md','docs/FR.md','RGBMerge.py'):
            self.assertIn('No\u00ebl', (ROOT/path).read_text(encoding='utf-8'))
        self.assertIn('Documentation fran\u00e7aise', (ROOT/'README.md').read_text(encoding='utf-8'))
