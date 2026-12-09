"""PTY disconnect regressions. Opt in to real SSHFS with RPI_SHARE_FUSE_TEST=1."""
import errno
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

BASE = Path(__file__).resolve().parents[1]
SCRIPT = BASE / "bin/rpi-share"

# All overrides are confined to the subprocess and task-specific directory.
FIXTURE = r'''
source "$1"
testdir=$2
BASE_MOUNT_DIR=$testdir/mappings
if [[ $3 == real ]]; then
    sshfs() { command sshfs "$@" -o "ssh_command=$testdir/transport"; }
else
    sudo() {
        if [[ $1 == mv && -e $testdir/register-failure ]]; then return 1; fi
        "$@"
    }
    root_controlled() { :; }
    mount_token() { parse_mountinfo "$1" boot < "$testdir/table-${1##*/}"; }
    sshfs() {
        printf '101 100 0:44 / %s rw - fuse.sshfs %s rw\n' "$2" "$SSHFS_NAME" > "$testdir/table-${2##*/}"
    }
    fusermount3() {
        [[ $1 == -u && $# == 2 ]] || exit 72
        printf '%s\n' "$2" >> "$testdir/unmounts"
        [[ ! -e $testdir/pretend-success ]] || return 0
        [[ ! -e $testdir/busy ]] || return 1
        : > "$testdir/table-${2##*/}"
    }
    # The acceptance failure must work even when filesystem probes fail.
    mountpoint() { echo "unexpected mountpoint probe" >&2; exit 92; }
fi
main --config "$testdir/catalog.json" "${@:4}"
'''


class Client:
    def __init__(self, path, mode, args):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.execvp("bash", ["bash", "-c", FIXTURE, "test", str(SCRIPT), str(path), mode, *args])
        self.output = b""

    def send(self, data):
        os.write(self.fd, data)

    def wait_text(self, fragment):
        deadline = time.monotonic() + 15
        while fragment not in self.output:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.fd], [], [], remaining)[0]:
                raise AssertionError(f"Timed out waiting for {fragment!r}: {self.output!r}")
            try:
                chunk = os.read(self.fd, 8192)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                chunk = b""
            if not chunk:
                raise AssertionError(f"Client exited before {fragment!r}: {self.output!r}")
            self.output += chunk

    def finish(self):
        for _ in range(150):
            result, status = os.waitpid(self.pid, os.WNOHANG)
            if result:
                self.pid = None
                os.close(self.fd)
                return os.waitstatus_to_exitcode(status)
            time.sleep(0.05)
        raise AssertionError(f"Client did not exit: {self.output!r}")

    def close(self):
        if self.pid is not None:
            os.kill(self.pid, signal.SIGTERM)
            self.send(b"q\n")
            self.finish()


class DisconnectTests(unittest.TestCase):
    real = os.environ.get("RPI_SHARE_FUSE_TEST") == "1"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="rpi-share-disconnect-"))
        self.mounts = self.root / "mappings"
        self.clients = []
        self.addCleanup(self.clean)
        shares = {}
        for name in ("first", "second"):
            (self.root / f"table-{name}").touch()
            shares[name] = {"mount_type": "sshfs", "remote_path": str(self.root / "remote")}
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps({"version": 1, "defaults": {"gateway": "lab", "share": "first"},
                                      "gateways": {"lab": {"host": "localhost"}}, "shares": shares}))
        catalog.chmod(0o600)
        (self.root / "remote").mkdir()
        (self.root / "remote/data").write_text("synthetic\n")
        if self.real:
            for path in ("/dev/fuse", "/usr/lib/openssh/sftp-server"):
                self.assertTrue(Path(path).exists(), path)
            subprocess.run(["sudo", "-n", "true"], check=True)
            transport = self.root / "transport"
            transport.write_text('#!/bin/sh\ncd -- "$(dirname -- "$0")" || exit 1\n'
                                 'test ! -e offline || exit 1\necho $$ > transport.pid\n'
                                 'exec /usr/lib/openssh/sftp-server\n')
            transport.chmod(0o700)

    def clean(self):
        for client in self.clients:
            client.close()
        if self.real:
            # Remove only this fixture's mounts with a normal user unmount.
            for line in Path("/proc/self/mountinfo").read_text().splitlines():
                path = Path(line.split()[4])
                if path.is_relative_to(self.mounts):
                    subprocess.run(["fusermount3", "-u", str(path)], check=True)
            if self.mounts.exists():
                subprocess.run(["sudo", "-n", "rm", "-r", "--", str(self.mounts)], check=True)
        shutil.rmtree(self.root)

    def client(self, args):
        result = Client(self.root, "real" if self.real else "mock", args)
        self.clients.append(result)
        return result

    def mount(self, name="first"):
        client = self.client(["-g", "lab", "-s", name, "-u", "test-user"])
        client.wait_text(b"Press Enter or Ctrl-C to disconnect.")
        if self.real:
            self.assertEqual((self.mounts / "lab" / name / "data").read_text(), "synthetic\n")
        return client

    def test_enter_ctrl_c_reconnect_and_preserve_second(self):
        second = self.mount("second")
        for disconnect in (b"\n", b"\x03"):
            client = self.mount()
            client.send(disconnect)
            client.wait_text(b"Disconnected.")
            self.assertEqual(client.finish(), 0)
            self.assertFalse((self.mounts / "lab/first").exists())
            self.assertTrue((self.mounts / "lab/second").is_dir())
            if self.real:
                self.assertEqual((self.mounts / "lab/second/data").read_text(), "synthetic\n")
        second.send(b"\n")
        second.wait_text(b"Disconnected.")
        self.assertEqual(second.finish(), 0)
        self.assertFalse(self.mounts.exists())

    def test_busy_repeated_sigint_and_retry(self):
        client = self.mount()
        if self.real:
            held = open(self.mounts / "lab/first/data", "rb")
        else:
            (self.root / "busy").touch()
        try:
            client.send(b"\x03")
            client.wait_text(b"Press Enter to retry")
            client.send(b"\x03")
            self.assertNotIn(b"Disconnected.", client.output)
        finally:
            if self.real:
                held.close()
            else:
                (self.root / "busy").unlink()
        client.send(b"\n")
        client.wait_text(b"Disconnected.")
        self.assertEqual(client.finish(), 0)
        self.assertFalse(self.mounts.exists())

    def test_transport_loss(self):
        client = self.mount()
        if self.real:
            (self.root / "offline").touch()
            os.kill(int((self.root / "transport.pid").read_text()), signal.SIGTERM)
        else:
            # The mock mount remains in mountinfo while all mountpoint probes fail.
            self.assertTrue((self.root / "table-first").stat().st_size)
        client.send(b"\x03")
        client.wait_text(b"Disconnected.")
        self.assertEqual(client.finish(), 0)
        self.assertFalse(self.mounts.exists())

    def test_verify_unmount_and_recover_with_cleanup(self):
        if self.real:
            self.skipTest("Requires a fault-injected unmount command")
        client = self.mount()
        fault = self.root / "pretend-success"
        fault.touch()
        client.send(b"\n")
        client.wait_text(b"Press Enter to retry")
        self.assertNotIn(b"Disconnected.", client.output)
        client.send(b"q\n")
        self.assertNotEqual(client.finish(), 0)
        self.assertTrue((self.mounts / "lab/.rpi-share-mount.first").is_file())
        fault.unlink()
        cleanup = self.client(["--cleanup", "--remove-dirs"])
        cleanup.wait_text(b"Disconnected.")
        self.assertEqual(cleanup.finish(), 0)
        self.assertFalse(self.mounts.exists())

    def test_registration_failure_recovers_owned_mount(self):
        if self.real:
            self.skipTest("Requires a fault-injected registration failure")
        (self.root / "register-failure").touch()
        client = self.client(["-g", "lab", "-s", "first", "-u", "test-user"])
        client.wait_text(b"Disconnected.")
        self.assertNotEqual(client.finish(), 0)
        self.assertFalse(self.mounts.exists())

    def test_foreign_mount_and_replaced_mount_identity(self):
        if self.real:
            self.skipTest("Requires simulated foreign mount IDs")
        client = self.mount()
        table = self.root / "table-first"
        # A foreign SSHFS can even recycle the same mount ID and device.
        fields = table.read_text().split()
        fields[-2] = "other-application"
        table.write_text(" ".join(fields) + "\n")
        client.send(b"\n")
        client.wait_text(b"Mount identity changed")
        self.assertNotEqual(client.finish(), 0)
        self.assertFalse((self.root / "unmounts").exists())
        receipt = self.mounts / "lab/.rpi-share-mount.first"
        fields = receipt.read_text().split()
        fields[0] = str(os.getuid() + 1)
        receipt.write_text(" ".join(fields) + "\n")
        cleanup = self.client(["--cleanup"])
        cleanup.wait_text(b"another account")
        self.assertEqual(cleanup.finish(), 0)
        receipt.unlink()
        cleanup = self.client(["--cleanup"])
        cleanup.wait_text(b"Leaving untracked mount in place")
        self.assertEqual(cleanup.finish(), 0)
        self.assertFalse((self.root / "unmounts").exists())


if __name__ == "__main__":
    unittest.main()
