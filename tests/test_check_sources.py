"""Tests for scripts/check_sources.py.

Each test copies the real sources into a temporary directory, applies one
mutation, and checks that the corresponding problem is reported.
"""

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_sources

COPIED_FILES = ("main.asm", "ARM.asm", "aarch64.asm", "README.md", "test_echo.py")


class SourceCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for name in COPIED_FILES:
            shutil.copyfile(ROOT / name, self.root / name)

    def tearDown(self):
        self._tmp.cleanup()

    def edit(self, name, old, new, *, replace_all=False):
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new) if replace_all else text.replace(old, new, 1),
                        encoding="utf-8")

    def problems(self):
        return check_sources.check_repository(self.root)

    def assertProblem(self, fragment):
        problems = self.problems()
        self.assertTrue(
            any(fragment in problem for problem in problems),
            f"{fragment!r} not found in {problems!r}",
        )

    def test_repository_sources_pass(self):
        self.assertEqual(check_sources.check_repository(ROOT), [])

    def test_detects_wrong_x86_64_syscall_number(self):
        self.edit("main.asm", ".equ SYS_socket, 41", ".equ SYS_socket, 42")
        self.assertProblem("main.asm: SYS_socket is 42, expected 41")

    def test_detects_wrong_arm_syscall_number(self):
        self.edit("ARM.asm", ".equ SYS_accept, 285", ".equ SYS_accept, 283")
        self.assertProblem("ARM.asm: SYS_accept is 283, expected 285")

    def test_detects_wrong_aarch64_syscall_number(self):
        self.edit("aarch64.asm", ".equ SYS_sendto, 206", ".equ SYS_sendto, 204")
        self.assertProblem("aarch64.asm: SYS_sendto is 204, expected 206")

    def test_detects_missing_constant(self):
        self.edit("main.asm", ".equ SYS_exit, 60\n", "")
        self.assertProblem("main.asm: missing .equ SYS_exit")

    def test_detects_unused_syscall_constant(self):
        self.edit("main.asm", ".section .rodata\n", ".equ SYS_fork, 57\n.section .rodata\n")
        self.assertProblem("main.asm: SYS_fork is defined but never used")

    def test_detects_reversed_port_byte_order(self):
        self.edit(
            "main.asm",
            ".byte LISTEN_PORT >> 8, LISTEN_PORT & 0xff",
            ".byte LISTEN_PORT & 0xff, LISTEN_PORT >> 8",
        )
        self.assertProblem("main.asm: sockaddr_in bytes are")

    def test_detects_wrong_address_family(self):
        self.edit("main.asm", ".short AF_INET", ".short 10")
        self.assertProblem("main.asm: sockaddr_in bytes are")

    def test_detects_port_drift_between_sources(self):
        self.edit("ARM.asm", ".equ LISTEN_PORT, 4919", ".equ LISTEN_PORT, 4920")
        problems = self.problems()
        self.assertTrue(any("disagree on LISTEN_PORT" in problem for problem in problems))
        self.assertTrue(any("ARM.asm: LISTEN_PORT is 4920" in problem for problem in problems))

    def test_detects_readme_port_mismatch(self):
        self.edit("README.md", "4919", "4920", replace_all=True)
        self.assertProblem("README.md: does not mention 127.0.0.1:4919")

    def test_detects_harness_port_mismatch(self):
        self.edit("test_echo.py", 'ADDRESS = ("127.0.0.1", 4919)', 'ADDRESS = ("127.0.0.1", 4920)')
        self.assertProblem("test_echo.py: ADDRESS is 127.0.0.1:4920, expected 127.0.0.1:4919")

    def test_detects_missing_gnu_stack_note(self):
        self.edit("main.asm", '.section .note.GNU-stack,"",@progbits\n', "")
        self.assertProblem("main.asm: missing .note.GNU-stack section")

    def test_detects_unknown_constant_in_sockaddr(self):
        self.edit("main.asm", ".zero 8", ".zero MISSING")
        self.assertProblem("main.asm: cannot read sockaddr_in: unknown constant 'MISSING'")

    def test_detects_unparseable_expression(self):
        self.edit("main.asm", ".equ BUFFER_SIZE, 1024", ".equ BUFFER_SIZE, 1024 +")
        self.assertProblem("main.asm: cannot parse expression")

    def test_cli_accepts_clean_tree_and_rejects_mutation(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(check_sources.main(["--root", str(self.root)]), 0)
        self.assertIn("PASS", stdout.getvalue())

        self.edit("main.asm", ".equ SYS_bind, 49", ".equ SYS_bind, 48")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(check_sources.main(["--root", str(self.root)]), 1)
        self.assertIn("FAIL", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
