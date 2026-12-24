#!/usr/bin/env python3
"""Receive one encrypted VPS dump and acknowledge its streamed plaintext checksum."""

import argparse
import hashlib
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

MANIFEST = re.compile(
    r"(transfer\.[A-Za-z0-9]{8}) ([0-9a-f]{64}) ([0-9]+) ([A-Za-z0-9_]+) ([0-9]+)\n"
)


def receive(args: argparse.Namespace) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*", args.host):
        raise ValueError("Invalid SSH host")
    os.umask(0o077)
    args.destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.destination.is_symlink() or args.destination.stat().st_mode & 0o077:
        raise ValueError("Backup destination must be a private directory")
    if args.key.is_symlink() or args.key.stat().st_mode & 0o077:
        raise ValueError("Private key permissions must exclude other users")
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", "ConnectTimeout=10", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
           args.host]

    def remote(command: str, *, waiting: bool = False, **kwargs):
        prefix = 'set -eu; umask 077; '
        if waiting:
            prefix += 'test -d "$HOME/news-agent/recovery/offsite" || exit 0; '
        prefix += 'cd "$HOME/news-agent/recovery/offsite"; '
        return subprocess.run(
            [*ssh, prefix + command],
            check=True, timeout=120, **kwargs,
        )

    deadline = time.monotonic() + args.timeout
    manifest = ""
    while time.monotonic() < deadline:
        result = remote(
            'for f in transfer.*/pending; do test -f "$f" || continue; '
            'test ! -f "${f%/pending}/verified" || continue; cat "$f"; done',
            capture_output=True, waiting=True,
        )
        for candidate in result.stdout.decode("ascii").splitlines(keepends=True):
            match = MANIFEST.fullmatch(candidate)
            if match and int(match[5]) > time.time():
                manifest = candidate
                break
        if manifest:
            break
        time.sleep(1)
    match = MANIFEST.fullmatch(manifest)
    if match is None:
        raise TimeoutError("No current backup request")
    transfer, expected, size, _, expires = match.groups()
    if not 0 < int(size) <= 2**31:
        raise ValueError("Backup exceeds receiver size limit")
    final = args.destination / (transfer + ".dump.cms")
    partial = final.with_suffix(".partial")
    if final.is_symlink() or partial.exists() or partial.is_symlink():
        raise FileExistsError("Unexpected transfer path; inspect it before retrying")
    try:
        if not final.exists():
            with partial.open("xb") as handle:
                remote("cat " + shlex.quote(transfer + "/archive.cms"), stdout=handle)
                handle.flush()
                os.fsync(handle.fileno())
        encrypted = final if final.exists() else partial
        proc = subprocess.Popen(
            [args.openssl, "cms", "-decrypt", "-binary", "-inform", "DER", "-in", str(encrypted),
             "-recip", str(args.certificate), "-inkey", str(args.key)], stdout=subprocess.PIPE,
        )
        digest = hashlib.sha256()
        count = 0
        try:
            while chunk := proc.stdout.read(1024 * 1024):
                count += len(chunk)
                digest.update(chunk)
                if count > int(size) or time.time() >= int(expires):
                    raise ValueError("Expired transfer or unexpected backup size")
            if proc.wait(timeout=10) or count != int(size) or digest.hexdigest() != expected:
                raise ValueError("Backup verification failed")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if encrypted == partial:
            os.rename(partial, final)
        receipt = final.with_suffix(".integrity")
        if receipt.exists():
            if receipt.is_symlink() or receipt.read_text() != manifest:
                raise ValueError("Existing receipt does not match this transfer")
        else:
            with receipt.open("x") as handle:
                handle.write(manifest)
                handle.flush()
                os.fsync(handle.fileno())
        directory = os.open(args.destination, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        remote(
            "cd " + shlex.quote(transfer) + '; test -f pending; cat > receipt; '
            'cmp -s manifest receipt; mv receipt verified', input=manifest.encode("ascii"),
        )
        return final
    finally:
        partial.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--certificate", type=Path, required=True)
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("timeout must be between 1 and 3600 seconds")
    result = receive(args)
    print(f"Encrypted backup verified and saved to {result}")


if __name__ == "__main__":
    main()
