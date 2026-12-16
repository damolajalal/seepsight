"""Static syntax checks for Streamlit entry points and workspace pages."""

import ast
import unittest
from pathlib import Path


class StreamlitPageSyntaxTests(unittest.TestCase):
    def test_entrypoint_and_workspace_pages_parse(self):
        root = Path(__file__).resolve().parents[1]
        paths = [
            root / "app.py",
            root / "pages" / "analysis.py",
            root / "pages" / "connect.py",
            root / "pages" / "ask.py",
            root / "pages" / "cases.py",
            root / "pages" / "findings.py",
        ]
        for path in paths:
            with self.subTest(path=str(path.relative_to(root))):
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


if __name__ == "__main__":
    unittest.main()
