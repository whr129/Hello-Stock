import argparse
import importlib.util
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "backup_receiver", ROOT / "scripts/receive-offsite-backup.py"
)
receiver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receiver)


@pytest.mark.parametrize("scenario", ["complete", "corrupt", "retry"])
def test_encrypted_transfer_acknowledges_only_verified_bytes(tmp_path, monkeypatch, scenario):
    corrupt = scenario == "corrupt"
    homebrew_openssl = Path("/opt/homebrew/bin/openssl")
    openssl = str(homebrew_openssl) if homebrew_openssl.exists() else shutil.which("openssl")
    if not openssl:
        pytest.skip("OpenSSL is unavailable")
    server = tmp_path / "server"
    deployment = server / "news-agent"
    recovery = deployment / "recovery"
    recovery.mkdir(parents=True)
    key = tmp_path / "private.pem"
    certificate = deployment / "backup-recipient.crt"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=isolated-test", "-keyout", str(key), "-out", str(certificate)],
        check=True, capture_output=True,
    )
    key.chmod(0o600)
    archive = recovery / "news_agent_fixture.dump"
    archive.write_bytes(b"isolated database fixture\n" * 100)
    import hashlib
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".dump.sha256").write_text(f"{digest}  {archive}\n")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    (binaries / "openssl").symlink_to(openssl)
    (binaries / "flock").write_text("#!/bin/sh\nexit 0\n")
    (binaries / "flock").chmod(0o700)
    env = {**os.environ, "DEPLOY_DIR": str(deployment), "HOME": str(server),
           "PATH": f"{binaries}:{os.environ['PATH']}"}
    hook = subprocess.Popen(
        ["bash", str(ROOT / "scripts/verify-offsite-backup.sh"), str(archive),
         str(archive) + ".sha256", "0009_test"], env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        timeout = time.monotonic() + 10
        pending = []
        while not pending and time.monotonic() < timeout and hook.poll() is None:
            pending = list(recovery.glob("offsite/transfer.*/pending"))
            time.sleep(0.05)
        assert pending, hook.communicate(timeout=1)
        transfer = pending[0].parent
        if corrupt:
            replacement = pending[0].read_text().replace(digest, "0" * 64)
            pending[0].write_text(replacement)
            (transfer / "manifest").write_text(replacement)
        original_run = subprocess.run
        failed_ack = []

        def local_ssh(command, **kwargs):
            if command[0] == "ssh":
                if (
                    scenario == "retry"
                    and "cmp -s manifest receipt" in command[-1]
                    and not failed_ack
                ):
                    failed_ack.append(True)
                    raise subprocess.CalledProcessError(255, "ssh")
                return original_run(["bash", "-c", command[-1]], env=env, **kwargs)
            return original_run(command, **kwargs)

        monkeypatch.setattr(subprocess, "run", local_ssh)
        args = argparse.Namespace(
            host="test-host", destination=tmp_path / "private-backups", key=key,
            certificate=certificate, openssl=openssl, timeout=3,
        )
        if corrupt:
            with pytest.raises(ValueError, match="verification failed"):
                receiver.receive(args)
            assert not (transfer / "verified").exists()
            assert not list(args.destination.iterdir())
        else:
            if scenario == "retry":
                with pytest.raises(subprocess.CalledProcessError):
                    receiver.receive(args)
                assert not (transfer / "verified").exists()
            saved = receiver.receive(args)
            assert saved.read_bytes() == (transfer / "archive.cms").read_bytes()
            assert b"isolated database fixture" not in saved.read_bytes()
            assert (transfer / "verified").read_bytes() == (transfer / "manifest").read_bytes()
            assert hook.communicate(timeout=5)[0].startswith(b"Encrypted off-host backup verified")
            assert hook.returncode == 0
    finally:
        if hook.poll() is None:
            hook.terminate()
            hook.communicate(timeout=5)


def test_receiver_rejects_shell_host_and_public_destination(tmp_path):
    args = argparse.Namespace(host="-oProxyCommand=bad", destination=tmp_path)
    with pytest.raises(ValueError, match="Invalid SSH host"):
        receiver.receive(args)
    args.host = "prod1"
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError, match="private directory"):
        receiver.receive(args)
