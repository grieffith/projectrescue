import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from rescue_core import (
    BackupSession, Cancelled, RescueError, classify, copy_batch, copy_verified,
    find_duplicates, hash_file, scan,
)


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.projects = self.base / "Projects with spaces"
        self.projects.mkdir()
        self.output = self.base / "Recovered"
        self.output.mkdir()

    def make(self, relative, data=b"project bytes"):
        path = self.projects / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_classification_formats(self):
        expected = {
            "x.AEP": "After Effects", "x.aepx": "After Effects",
            "x.blend": "Blender", "x.blend12": "Blender",
            "x.psd": "Photoshop", "x.psb": "Photoshop",
            "x.flp": "FL Studio", "x.prproj": "Premiere Pro",
        }
        for name, app in expected.items():
            with self.subTest(name=name):
                self.assertEqual(classify(Path(name))[0], app)
        self.assertIsNone(classify(Path("x.mp4")))
        self.assertIsNone(classify(Path("x.blendx")))

    def test_classification_backups(self):
        for path in ("Adobe After Effects Auto-Save/x.aep", "Backups/x.flp",
                     "AutoRecover/x.psb", "x_autosave.blend"):
            self.assertEqual(classify(Path(path))[1], "Backup / autosave")
        self.assertEqual(classify(Path("x.blend2"))[1], "Save version")
        self.assertEqual(classify(Path("quit.blend"))[1], "Last session")

    def test_scan_recursive_order_empty_and_case(self):
        old = self.make("old.AEP")
        new = self.make("日本語/empty.PSD", b"")
        self.make("not-a-project.mp4")
        os.utime(old, ns=(1_000_000_000, 1_000_000_000))
        os.utime(new, ns=(2_000_000_000, 2_000_000_000))
        result = scan([self.projects])
        self.assertEqual([c.path for c in result.files], [new, old])
        self.assertTrue(result.files[0].empty)
        self.assertFalse(result.files[1].empty)

    def test_overlapping_roots_and_exclusion(self):
        a = self.make("work/a.aep")
        self.make("work/ignored/x.psd")
        self.make("node_modules/ignored.blend")
        result = scan([self.projects, a.parent], excluded=[a.parent / "ignored"])
        self.assertEqual([c.path for c in result.files], [a])

    def test_missing_root_reported(self):
        result = scan([self.projects / "missing"])
        self.assertEqual(result.warning_count, 1)
        self.assertEqual(result.files, [])

    def test_scan_caps(self):
        for i in range(10):
            self.make(f"{i}.aep")
        self.assertTrue(scan([self.projects], max_entries=3).limited)
        limited = scan([self.projects], max_files=2)
        self.assertTrue(limited.limited)
        self.assertEqual(len(limited.files), 2)

    def test_scan_cancel(self):
        self.make("a.aep")
        event = Event()
        event.set()
        result = scan([self.projects], cancel=event)
        self.assertTrue(result.cancelled)
        self.assertFalse(result.files)

    def test_symlink_skipped(self):
        outside = self.output / "external.blend"
        outside.write_bytes(b"external")
        try:
            (self.projects / "link.blend").symlink_to(outside)
            (self.projects / "junction").symlink_to(self.output, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Host does not permit symbolic links")
        self.assertFalse(scan([self.projects]).files)
        with self.assertRaises(RescueError):
            copy_verified(self.projects / "link.blend", self.output)
        with self.assertRaises(RescueError):
            hash_file(self.projects / "junction" / outside.name)

    def test_duplicates_content_not_name_or_size(self):
        a = self.make("a.blend", b"abc")
        b = self.make("folder/b.blend1", b"abc")
        c = self.make("other/a.blend", b"abd")
        self.make("empty.blend", b"")
        self.make("empty2.blend", b"")
        groups = find_duplicates(scan([self.projects]).files).groups
        self.assertEqual(set(groups), {a, b})
        self.assertEqual(groups[a], groups[b])
        self.assertNotIn(c, groups)

    def test_duplicates_changed_since_scan(self):
        a = self.make("a.aep", b"abc")
        self.make("b.aep", b"abc")
        files = scan([self.projects]).files
        a.write_bytes(b"changed")
        result = find_duplicates(files)
        self.assertFalse(result.groups)
        self.assertEqual(len(result.warnings), 1)

    def test_copy_byte_exact_and_unique(self):
        source = self.make("日本語/a scene.blend1", b"\x00\x01\xff" * 700000)
        prior = source.read_bytes()
        first = copy_verified(source, self.output)
        second = copy_verified(source, self.output)
        self.assertNotEqual(first.output, second.output)
        self.assertEqual(first.output.name, source.name)
        self.assertEqual(second.output.read_bytes(), prior)
        self.assertEqual(first.output.read_bytes(), prior)
        self.assertEqual(hash_file(first.output), first.digest)
        self.assertEqual(source.read_bytes(), prior)

    def test_same_filename_from_different_directories(self):
        a = self.make("a/same.aep", b"one")
        b = self.make("b/same.aep", b"two")
        result = copy_batch([a, b], self.output)
        self.assertEqual(len(result.copied), 2)
        self.assertEqual({c.output.read_bytes() for c in result.copied}, {b"one", b"two"})

    def test_empty_copy_does_not_create_output(self):
        source = self.make("empty.aep", b"")
        with self.assertRaises(RescueError):
            copy_verified(source, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_does_not_replace_existing_destination_files(self):
        existing = self.output / "scene.aep"
        existing.write_bytes(b"keep")
        source = self.make("scene.aep")
        result = copy_verified(source, self.output)
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertNotEqual(result.output, existing)

    def test_source_changed_during_copy(self):
        source = self.make("a.aep", b"original")
        import rescue_core
        real_verify = rescue_core.verify_source
        def change(path, handle, before):
            source.write_bytes(b"edited source")
            real_verify(path, handle, before)
        with patch("rescue_core.verify_source", side_effect=change):
            with self.assertRaises(RescueError):
                copy_verified(source, self.output)
        self.assertEqual(source.read_bytes(), b"edited source")
        self.assertFalse(list(self.output.iterdir()))

    def test_no_space(self):
        source = self.make("a.aep")
        with patch("rescue_core.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaisesRegex(RescueError, "free space"):
                copy_verified(source, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_cancel_before_copy(self):
        source = self.make("a.aep")
        cancel = Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            copy_verified(source, self.output, cancel=cancel)
        self.assertFalse(list(self.output.iterdir()))

    def test_cancel_during_verification_cleans_partial(self):
        source = self.make("a.aep")
        with patch("rescue_core.hash_file", side_effect=Cancelled("cancelled")):
            with self.assertRaises(Cancelled):
                copy_verified(source, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_fallback_on_disk_without_hard_links(self):
        source = self.make("a.flp", b"audio project")
        with patch("rescue_core.os.link", side_effect=OSError("unsupported")):
            result = copy_verified(source, self.output)
        self.assertEqual(result.output.read_bytes(), source.read_bytes())
        self.assertEqual(list(result.output.parent.iterdir()), [result.output])

    def test_batch_partial_success(self):
        source = self.make("a.aep")
        result = copy_batch([source, self.projects / "missing.aep", source], self.output)
        self.assertEqual(len(result.copied), 1)
        self.assertEqual(len(result.errors), 1)

    def test_periodic_backup_only_changed_bytes(self):
        source = self.make("a.flp", b"one")
        session = BackupSession((source,), self.output)
        self.assertEqual(len(session.run().copied), 1)
        os.utime(source, None)  # timestamp changes alone must not make a new copy
        self.assertEqual(session.run().unchanged, 1)
        source.write_bytes(b"two")
        self.assertEqual(len(session.run().copied), 1)
        self.assertEqual(session.run().unchanged, 1)
        self.assertEqual(len(list(self.output.iterdir())), 2)

    def test_invalid_destination(self):
        source = self.make("a.aep")
        with self.assertRaises(OSError):
            copy_verified(source, self.output / "missing")
        self.assertEqual(source.read_bytes(), b"project bytes")


if __name__ == "__main__":
    unittest.main()
