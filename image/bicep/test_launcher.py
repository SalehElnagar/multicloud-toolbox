"""Exercise the Linux launcher with small fixtures and an isolated download boundary."""

import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


class LauncherTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.launcher = self.root / "bicep"
        shutil.copy2(Path(__file__).with_name("bicep"), self.launcher)
        self.payload = b'#!/bin/sh\nprintf "%s\\n" "$@"\nexit 17\n'
        fixture = self.root / "response"
        fixture.write_bytes(self.payload)
        arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
        (self.root / "artifacts.tsv").write_text(
            "version\tarchitecture\turl\tsha256\tsize\n"
            f"1.0.0\t{arch}\thttps://example.invalid/tool\t"
            f"{hashlib.sha256(self.payload).hexdigest()}\t{len(self.payload)}\n"
        )
        self.cache = self.root / "cache"
        self.executable = self.cache / "multicloud-toolbox" / "bicep" / "1.0.0" / arch / "bicep"
        self.env = dict(os.environ, PATH=f"{self.root}:{os.defpath}",
                        XDG_CACHE_HOME=str(self.cache), FIXTURE=str(self.root))
        self.curl = self.root / "curl"
        self.curl.write_text(
            '#!/bin/sh\necho download >> "$FIXTURE/requests"\nsleep 0.1\ncat "$FIXTURE/response"\n'
        )
        self.curl.chmod(0o700)

    def invoke(self):
        return subprocess.run([self.launcher, "build", "with spaces", ""], env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_concurrent_first_use_installs_once_and_reuses_cache_offline(self):
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(lambda _: self.invoke(), range(4)))
        self.curl.write_text('#!/bin/sh\nexit 1\n')
        results.append(self.invoke())
        for result in results:
            self.assertEqual(result.returncode, 17, result.stderr)
            self.assertEqual(result.stdout, "build\nwith spaces\n\n")
        self.assertEqual((self.root / "requests").read_text(), "download\n")
        self.assertEqual(self.executable.stat().st_mode & 0o777, 0o700)

    def test_bad_cache_and_download_are_rejected_then_repair_succeeds(self):
        self.executable.parent.mkdir(parents=True)
        bad_payload = self.payload.replace(b"17", b"99")
        self.executable.write_bytes(bad_payload)
        self.executable.chmod(0o700)
        (self.root / "response").write_bytes(bad_payload)
        result = self.invoke()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("SHA-256", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(self.executable.with_name(".download").exists())
        (self.root / "response").write_bytes(self.payload)
        self.assertEqual(self.invoke().returncode, 17)
        self.assertEqual(self.executable.read_bytes(), self.payload)

    def test_insecure_existing_directory_is_rejected_before_download(self):
        self.cache.mkdir()
        shared = self.cache / "multicloud-toolbox"
        shared.mkdir()
        shared.chmod(0o777)
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertIn("shared write", result.stderr)
        self.assertFalse((self.root / "requests").exists())


if __name__ == "__main__":
    unittest.main()
