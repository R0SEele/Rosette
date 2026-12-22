import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import updater as u


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/"墨玫 测试"
        self.root.mkdir()
        (self.root/"data").mkdir()
        (self.root/"data"/"keep").write_text("private")
        (self.root/"installed.flag").write_bytes(b"installed")
        shared = os.urandom(u.BLOCK*3)
        common = {name: name.encode() for name in u.REQUIRED}
        self.old = dict(common, **{"Engine/VERSION": b"1.5.0\n", "Engine/retired.py": b"old",
                                  u.PROGRAM: shared+b"before"})
        self.new = dict(common, **{"Engine/VERSION": b"1.5.1\n", "Engine/added.py": b"new",
                                  u.PROGRAM: b"header"+shared+b"after"})
        old = self.build("1.5.0", self.old)
        self.full = self.build("1.5.1", self.new)
        with zipfile.ZipFile(old) as z:
            for name in z.namelist():
                path = self.root/name.removeprefix("Rosette/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(z.read(name))
        self.delta = u.make_delta(old, self.full, self.base)

    def build(self, version, files):
        path = self.base/(version+".zip")
        with zipfile.ZipFile(path, "w") as z:
            for name, content in files.items():
                z.writestr("Rosette/"+name, content)
            z.writestr("Rosette/"+u.INDEX, u.index(version, {k: u.digest(v) for k, v in files.items()}))
        return path

    def apply(self, path, probe=lambda *_: None):
        u.install(self.root, path, u.digest(path.read_bytes()), "1.5.1", probe)

    def check_files(self, expected):
        for name, content in expected.items():
            self.assertEqual((self.root/name).read_bytes(), content)
        self.assertEqual((self.root/"data"/"keep").read_text(), "private")
        self.assertEqual((self.root/"installed.flag").read_bytes(), b"installed")
        self.assertFalse((self.root/".rosette-update").exists())
        self.assertEqual(set(json.loads((self.root/u.INDEX).read_bytes())["files"]), set(expected))

    def test_patch_reuses_shifted_runtime(self):
        self.assertLess(self.delta.stat().st_size, self.full.stat().st_size//8)
        self.apply(self.delta)
        self.check_files(self.new)
        self.assertFalse((self.root/"Engine/retired.py").exists())

    def test_missing_base_can_recover_from_full_package(self):
        (self.root/u.PROGRAM).unlink()
        with self.assertRaises(FileNotFoundError):
            self.apply(self.delta)
        self.apply(self.full)
        self.check_files(self.new)

    def test_failed_probe_rolls_back(self):
        def fail(root, version):
            self.assertEqual((root/u.PROGRAM).read_bytes(), self.new[u.PROGRAM])
            raise RuntimeError("failed probe")
        with self.assertRaisesRegex(RuntimeError, "failed probe"):
            self.apply(self.delta, fail)
        self.check_files(self.old)
        self.assertFalse((self.root/"Engine/added.py").exists())

    def test_locked_file_rolls_back_earlier_writes(self):
        replace = os.replace
        def lock(src, dest):
            if "stage" in src.parts and dest == self.root/u.PROGRAM:
                raise PermissionError("locked")
            replace(src, dest)
        with patch.object(u.os, "replace", lock), self.assertRaises(PermissionError):
            self.apply(self.full)
        self.check_files(self.old)

    def test_untracked_data_and_modified_files_are_never_overwritten(self):
        for name in ("Engine/added.py", "Engine/retired.py"):
            (self.root/name).write_bytes(b"personal")
            with self.assertRaises(ValueError):
                self.apply(self.full)
            self.assertEqual((self.root/name).read_bytes(), b"personal")
            (self.root/name).unlink()

    def test_corruption_rejected(self):
        sha = u.digest(self.delta.read_bytes())
        with self.delta.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaises(ValueError):
            u.install(self.root, self.delta, sha, "1.5.1")
        self.check_files(self.old)
        with self.assertRaises(ValueError):
            u.reconstruct(b"older", [[4, 2]], b"")
        with self.assertRaises(ValueError):
            u.reconstruct(b"", [[-1, 2]], b"x")

    def test_index_rejects_escape_duplicate_and_reserved_paths(self):
        for bad in ["../test", "data/keep", "Engine/../data", "Engine/NUL.txt", "Engine/abc.",
                    "Engine/a:b", "Engine/desktop.PY", "Engine//x", "Engine/a\\b"]:
            files = {k: u.digest(v) for k, v in self.old.items()}
            files[bad] = "0"*64
            with self.assertRaises(ValueError, msg=bad):
                u.parse_index(u.index("1.5.0", files), "1.5.0")

    def test_no_downgrade_or_source_override(self):
        (self.root/".git").mkdir()
        with self.assertRaises(ValueError):
            self.apply(self.delta)
        (self.root/".git").rmdir()
        self.apply(self.full)
        with self.assertRaises(ValueError):
            self.apply(self.full)
        self.check_files(self.new)
