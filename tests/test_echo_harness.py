"""Tests for test_echo.py using small Python echo programs as stand-ins.

The assembly binaries cannot run on every development host, but the harness
itself can be exercised against Python programs that speak the same protocol.
These tests run on Windows and POSIX hosts alike.
"""

import contextlib
import io
import socket
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import test_echo

FAKE_SERVER = textwrap.dedent(
    """\
    import socket
    import sys
    import time

    mode = sys.argv[1]
    address = ("127.0.0.1", int(sys.argv[2]))

    if mode == "exit-early":
        raise SystemExit(3)
    if mode == "exit-zero":
        raise SystemExit(0)
    if mode == "hang-start":
        time.sleep(30)
        raise SystemExit(0)
    if mode == "slow-start":
        time.sleep(0.4)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(address)
    except OSError:
        raise SystemExit(1)
    server.listen(1)
    connection, _ = server.accept()
    with connection:
        if mode == "single-read":
            data = connection.recv(1024)
            if data:
                connection.sendall(data)
            while connection.recv(1024):
                pass
            raise SystemExit(0)
        if mode == "wrong-echo":
            connection.sendall(b"wrong")
            while connection.recv(1024):
                pass
            raise SystemExit(0)
        if mode == "reset":
            import struct
            if sys.platform == "win32":
                linger = struct.pack("HH", 1, 0)
            else:
                linger = struct.pack("ii", 1, 0)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
            raise SystemExit(0)
        while True:
            data = connection.recv(1024)
            if not data:
                break
            connection.sendall(data)
        if mode == "no-exit":
            time.sleep(30)
    raise SystemExit(0)
    """
)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class EchoHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.fake = Path(cls._tmp.name) / "fake_echo.py"
        cls.fake.write_text(FAKE_SERVER, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def command(self, mode, port):
        return [sys.executable, str(self.fake), mode, str(port)]

    def address(self, port):
        return ("127.0.0.1", port)

    def test_small_binary_payload_is_echoed(self):
        port = free_port()
        test_echo.check_echo(
            self.command("good", port), b"echo\x00\xff\n", self.address(port)
        )

    def test_streaming_echo_handles_several_buffers(self):
        port = free_port()
        test_echo.check_echo(
            self.command("good", port), b"S" * 4096, self.address(port)
        )

    def test_empty_payload_is_accepted(self):
        port = free_port()
        test_echo.check_echo(self.command("good", port), b"", self.address(port))

    def test_chunked_payload_is_reassembled(self):
        port = free_port()
        chunks = (b"alpha", b"beta\x00", b"gamma")
        test_echo.check_chunked_echo(
            self.command("good", port), chunks, self.address(port)
        )

    def test_connect_waits_for_a_slow_server(self):
        port = free_port()
        test_echo.check_echo(
            self.command("slow-start", port), b"ping", self.address(port)
        )

    def test_single_read_server_fails_large_payload(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "Expected"):
            test_echo.check_echo(
                self.command("single-read", port), b"B" * 2048, self.address(port)
            )

    def test_wrong_bytes_are_rejected(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "Expected"):
            test_echo.check_echo(
                self.command("wrong-echo", port), b"ping", self.address(port)
            )

    def test_connection_reset_is_reported(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "Connection to the echo program failed"):
            test_echo.check_echo(
                self.command("reset", port), b"ping", self.address(port)
            )

    def test_server_that_never_closes_fails(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "did not finish the exchange"):
            test_echo.check_echo(
                self.command("no-exit", port),
                b"ping",
                self.address(port),
                timeout=1.0,
            )

    def test_server_that_exits_early_fails(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "exited before connecting"):
            test_echo.check_echo(
                self.command("exit-early", port),
                b"ping",
                self.address(port),
                timeout=2.0,
            )

    def test_server_that_never_listens_fails(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "did not listen"):
            test_echo.check_echo(
                self.command("hang-start", port),
                b"ping",
                self.address(port),
                timeout=0.5,
            )

    def test_occupied_port_requires_exit_status_one(self):
        port = free_port()
        test_echo.check_occupied_port(
            self.command("good", port), self.address(port), timeout=3.0
        )

    def test_occupied_port_rejects_other_exit_status(self):
        port = free_port()
        with self.assertRaisesRegex(AssertionError, "Expected exit status 1"):
            test_echo.check_occupied_port(
                self.command("exit-zero", port), self.address(port), timeout=3.0
            )

    def test_check_all_runs_the_full_matrix(self):
        port = free_port()
        test_echo.check_all(self.command("good", port), self.address(port))


class CommandLineTests(unittest.TestCase):
    def test_parse_timeout_defaults_when_option_is_absent(self):
        timeout, args = test_echo.parse_timeout(["prog", "--timeout", "9"])
        self.assertEqual(timeout, test_echo.DEFAULT_TIMEOUT)
        self.assertEqual(args, ["prog", "--timeout", "9"])

    def test_parse_timeout_accepts_both_forms(self):
        self.assertEqual(test_echo.parse_timeout(["--timeout", "12.5", "prog"]),
                         (12.5, ["prog"]))
        self.assertEqual(test_echo.parse_timeout(["--timeout=3", "prog", "arg"]),
                         (3.0, ["prog", "arg"]))

    def test_parse_timeout_rejects_bad_values(self):
        cases = (
            ["--timeout"],
            ["--timeout", "abc", "prog"],
            ["--timeout", "0", "prog"],
            ["--timeout=-1", "prog"],
            ["--timeout=nan", "prog"],
        )
        for argv in cases:
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                test_echo.parse_timeout(argv)

    def test_main_without_program_returns_usage_error(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(test_echo.main([]), 2)
        self.assertIn("Usage", stderr.getvalue())

    def test_main_with_bad_timeout_returns_usage_error(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(test_echo.main(["--timeout", "abc", "prog"]), 2)
        self.assertIn("invalid timeout", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
