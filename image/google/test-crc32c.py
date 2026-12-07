#!/usr/bin/env python3
"""Compare CLI exit status and streams with the vendor's CRC32C component."""

import re
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path


def invoke(binary, arguments, payload):
    run = subprocess.run([binary, *arguments], input=payload, capture_output=True, timeout=10)
    stdout = run.stdout.replace(binary.encode(), b"gcloud-crc32c")
    stderr = re.sub(rb"(?m)^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} ", b"", run.stderr)
    stderr = stderr.replace(binary.encode(), b"gcloud-crc32c")
    return run.returncode, stdout, stderr


def file_and_data_cases(fixture):
    for offset, length, encode in product(
        ("-1", "0", "2", "9", "20", "9223372036854775807"),
        ("-1", "0", "3", "9", "99", "9223372036854775807"),
        ("false", "true"),
    ):
        flags = ["-o", offset, "-l", length, f"-e={encode}"]
        yield [*flags, fixture], b""
        yield [*flags, "-d", "123456789"], b""


def command_cases(directory):
    fixture = str(directory / "checksum test")
    Path(fixture).write_bytes(b"123456789")
    empty_file = directory / "empty"
    empty_file.touch()
    binary_file = directory / "binary"
    payload = bytes(range(256)) * 513
    binary_file.write_bytes(payload)
    yield from file_and_data_cases(fixture)
    for arguments, input_bytes in (
        ([], b""),
        (["-"], payload),
        (["-e", "-"], payload),
        (["-l", "0", "-o", "0", "-"], payload),
        (["-o", "-1", "-"], payload),
        (["-l", "-1", "-"], payload),
        (["-d="], b""),
        (["-d", "a b"], b""),
        (["-d", "é"], b""),
        (["-d", "a", "-d", "b"], b""),
        (["-d", "x", fixture], b""),
        ([fixture, "-e"], b""),
        ([fixture, fixture], b""),
        (["--", fixture], b""),
        (["-help"], b""),
        (["--help"], b""),
        (["--unknown"], b""),
        (["-l", "invalid"], b""),
        (["-d"], b""),
        ([str(empty_file)], b""),
        (["-e", str(binary_file)], b""),
        ([str(directory)], b""),
        ([str(directory / "missing")], b""),
        (["-l", "1", "/dev/zero"], b""),
        (["-o", "1", "-l", "1", "/dev/stdin"], b"123456789"),
    ):
        yield arguments, input_bytes


def main(vendor, replacement):
    with tempfile.TemporaryDirectory() as directory:
        for count, (arguments, payload) in enumerate(command_cases(Path(directory)), start=1):
            expected = invoke(vendor, arguments, payload)
            observed = invoke(replacement, arguments, payload)
            if expected != observed:
                raise AssertionError(f"Arguments {arguments!r}\nvendor {expected!r}\nreplacement {observed!r}")
    if invoke(replacement, ["-e", "-d", "123456789"], b"") != (0, b"4waSgw==\n", b""):
        raise AssertionError("CRC32C failed the Castagnoli check vector")
    print(f"Matched the vendor CRC32C executable in {count} cases.")


if __name__ == "__main__":
    main(*sys.argv[1:])
