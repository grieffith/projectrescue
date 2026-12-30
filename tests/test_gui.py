import tempfile
import unittest
from pathlib import Path

from projectrescue import App, date_text, size_text
from rescue_core import scan


class GuiHelpersTests(unittest.TestCase):
    def test_size_and_date(self):
        self.assertEqual(size_text(0), "0 B")
        self.assertEqual(size_text(1024), "1.0 KB")
        self.assertRegex(date_text(1700000000000000000), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_window_smoke_and_filters(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        self.addCleanup(root.destroy)
        root.withdraw()
        app = App(root)
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            (p / "a.aep").write_bytes(b"test")
            (p / "b.blend").write_bytes(b"test")
            app._add_roots([p])
            app.files = scan([p]).files
            app.render()
            root.update_idletasks()
            self.assertEqual(len(app.table.get_children()), 2)
            app.app_filter.set("Blender")
            self.assertEqual(len(app.table.get_children()), 1)
            app.search.set("nonexistent")
            self.assertEqual(len(app.table.get_children()), 0)
