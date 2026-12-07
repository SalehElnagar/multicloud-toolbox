"""Offline regression tests for release/source-assets.sh extract-spdx (GNU tar/coreutils, jq)."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
INTOTO = "application/vnd.in-toto+json"
ARTIFACT = "application/vnd.docker.attestation.manifest.v1+json"
SPDX = "https://spdx.dev/Document"
MISSING = object()


def add_blob(blobs, value, media_type):
    data = json.dumps(value).encode()
    digest = hashlib.sha256(data).hexdigest()
    blobs["blobs/sha256/" + digest] = data
    return {"mediaType": media_type, "digest": "sha256:" + digest, "size": len(data)}


class SbomBinding(unittest.TestCase):
    def extract(self, *, outer="correct", inner="empty", artifact=ARTIFACT,
                corrupt=None, layer_size_error=False, target_type=MANIFEST,
                statement_type="https://in-toto.io/Statement/v1"):
        blobs = {}
        config = add_blob(blobs, {}, "application/vnd.oci.image.config.v1+json")
        target = add_blob(blobs, {"schemaVersion": 2, "mediaType": target_type,
                                  "config": config, "layers": []}, MANIFEST)
        right = {"name": "image", "digest": {"sha256": target["digest"][7:]}}
        wrong = {"name": "other", "digest": {"sha256": "0" * 64}}
        document = {"SPDXID": "SPDXRef-DOCUMENT", "spdxVersion": "SPDX-2.3",
                    "packages": [{"SPDXID": "SPDXRef-Package"}]}
        statement = {"_type": statement_type, "predicateType": SPDX, "predicate": document}
        if inner != "missing":
            statement["subject"] = {"empty": [], "correct": [right], "mixed": [right, wrong],
                                    "null": None, "object": {}}[inner]
        spdx = add_blob(blobs, statement, INTOTO)
        spdx["annotations"] = {"in-toto.io/predicate-type": SPDX}
        if layer_size_error:
            spdx["size"] += 1
        prov = add_blob(blobs, {}, INTOTO)
        prov["annotations"] = {"in-toto.io/predicate-type": "https://slsa.dev/provenance/v1"}
        manifest = {"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": [spdx, prov]}
        if artifact is not MISSING:
            manifest["artifactType"] = artifact
        if outer != "missing":
            manifest["subject"] = {"correct": target, "wrong": {**target, "digest": "sha256:" + "0" * 64},
                                   "size": {**target, "size": target["size"] + 1},
                                   "type": {**target, "mediaType": INTOTO}, "null": None}[outer]
        attestation = add_blob(blobs, manifest, MANIFEST)
        if corrupt:
            descriptor = {"target": target, "statement": spdx, "attestation": attestation}[corrupt]
            blobs["blobs/sha256/" + descriptor["digest"][7:]] += b" "

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            archive = out / "image.tar"
            with tarfile.open(archive, "w") as bundle:
                for name, data in blobs.items():
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    bundle.addfile(member, io.BytesIO(data))
            result = subprocess.run(["bash", str(ROOT / "release/source-assets.sh"), "extract-spdx",
                                     str(archive), target["digest"], attestation["digest"], str(out)],
                                    capture_output=True, text=True)
            if result.returncode == 0:
                self.assertEqual(json.loads((out / "platform.spdx.json").read_text()), document)
            return result

    def test_bound_statements(self):
        for case in ({}, {"inner": "correct"}, {"inner": "correct", "outer": "missing", "artifact": MISSING}):
            with self.subTest(case=case):
                result = self.extract(**case)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unbound_or_contradictory_statements(self):
        for case in ({"outer": "missing", "artifact": MISSING}, {"outer": "null", "inner": "correct"},
                     {"artifact": MISSING}, {"artifact": "text/plain"}, {"outer": "wrong", "inner": "correct"},
                     {"outer": "size"}, {"outer": "type"}, {"inner": "mixed"}, {"inner": "missing"},
                     {"inner": "null"}, {"inner": "object"}, {"statement_type": "other"},
                     {"target_type": INTOTO}, {"layer_size_error": True}):
            with self.subTest(case=case):
                self.assertNotEqual(self.extract(**case).returncode, 0)

    def test_digest_mismatches(self):
        for blob in ("attestation", "statement", "target"):
            with self.subTest(blob=blob):
                self.assertNotEqual(self.extract(corrupt=blob).returncode, 0)


if __name__ == "__main__":
    unittest.main()
