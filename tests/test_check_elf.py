"""Tests for scripts/check_elf.py using synthetic ELF files.

The builder below creates the smallest ELF that the checker accepts, so the
tests do not depend on Zig being installed or on a previous build.
"""

import contextlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_elf


def build_elf(
    arch,
    *,
    text=None,
    sym_type=check_elf.STT_FUNC,
    sym_size=None,
    include_start=True,
    interp=False,
    dynamic=False,
    entry=None,
    text_flags=0x6,
    machine=None,
    elf_type=check_elf.ET_EXEC,
):
    target = check_elf.TARGETS[arch]
    is64 = target["elf_class"] == check_elf.ELFCLASS64
    if machine is None:
        machine = target["machine"]
    if text is None:
        text = target["syscall"] * target["syscalls"]

    text_addr = 0x401000
    if entry is None:
        entry = text_addr

    ehsize = 64 if is64 else 52
    phentsize = 56 if is64 else 32
    shentsize = 64 if is64 else 40
    symsize = 24 if is64 else 16
    phnum = 1 + int(interp) + int(dynamic)
    phoff = ehsize

    text_off = (phoff + phnum * phentsize + 15) & ~15
    symtab = b"\0" * symsize
    if include_start:
        size = len(text) if sym_size is None else sym_size
        if is64:
            entry_bytes = struct.pack(
                "<IBBHQQ", 1, (1 << 4) | sym_type, 0, 1, text_addr, size
            )
        else:
            entry_bytes = struct.pack(
                "<IIIBBH", 1, text_addr, size, (1 << 4) | sym_type, 0, 1
            )
        symtab += entry_bytes
    sym_off = (text_off + len(text) + 7) & ~7
    strtab = b"\0_start\0"
    strtab_off = sym_off + len(symtab)
    shstr = b"\0.text\0.symtab\0.strtab\0.shstrtab\0"
    shstr_off = strtab_off + len(strtab)
    shoff = (shstr_off + len(shstr) + 7) & ~7
    total = shoff + 5 * shentsize
    buffer = bytearray(total)

    ident = bytearray(16)
    ident[:4] = b"\x7fELF"
    ident[4] = target["elf_class"]
    ident[5] = 1
    ident[6] = 1
    buffer[:16] = ident
    if is64:
        struct.pack_into(
            "<HHIQQQIHHHHHH", buffer, 16, elf_type, machine, 1, entry, phoff, shoff,
            0, ehsize, phentsize, phnum, shentsize, 5, 4,
        )
    else:
        struct.pack_into(
            "<HHIIIIIHHHHHH", buffer, 16, elf_type, machine, 1, entry, phoff, shoff,
            0, ehsize, phentsize, phnum, shentsize, 5, 4,
        )

    def program_header(index, p_type):
        offset = phoff + index * phentsize
        if is64:
            struct.pack_into(
                "<IIQQQQQQ", buffer, offset, p_type, 5, 0, 0x400000, 0x400000,
                total, total, 0x1000,
            )
        else:
            struct.pack_into(
                "<IIIIIIII", buffer, offset, p_type, 0, 0x400000, 0x400000,
                total, total, 5, 0x1000,
            )

    program_header(0, check_elf.PT_LOAD)
    next_header = 1
    if interp:
        program_header(next_header, check_elf.PT_INTERP)
        next_header += 1
    if dynamic:
        program_header(next_header, check_elf.PT_DYNAMIC)

    buffer[text_off : text_off + len(text)] = text
    buffer[sym_off : sym_off + len(symtab)] = symtab
    buffer[strtab_off : strtab_off + len(strtab)] = strtab
    buffer[shstr_off : shstr_off + len(shstr)] = shstr

    def section_header(index, name, sh_type, flags, addr, offset, size, link, info, entsize, align):
        where = shoff + index * shentsize
        if is64:
            struct.pack_into(
                "<IIQQQQIIQQ", buffer, where, name, sh_type, flags, addr, offset,
                size, link, info, align, entsize,
            )
        else:
            struct.pack_into(
                "<IIIIIIIIII", buffer, where, name, sh_type, flags, addr, offset,
                size, link, info, align, entsize,
            )

    section_header(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    section_header(
        1, shstr.index(b".text"), 1, text_flags, text_addr, text_off, len(text),
        0, 0, 0, 16,
    )
    section_header(
        2, shstr.index(b".symtab"), 2, 0, 0, sym_off, len(symtab), 3,
        1 if include_start else 0, symsize, 8,
    )
    section_header(3, shstr.index(b".strtab"), 3, 0, 0, strtab_off, len(strtab), 0, 0, 0, 1)
    section_header(4, shstr.index(b".shstrtab"), 3, 0, 0, shstr_off, len(shstr), 0, 0, 0, 1)
    return bytes(buffer)


class CheckElfTests(unittest.TestCase):
    def test_accepts_valid_binaries_for_each_architecture(self):
        for arch in ("x86_64", "arm", "aarch64"):
            with self.subTest(arch=arch):
                result = check_elf.check_elf(build_elf(arch), arch)
                self.assertEqual(result["arch"], arch)
                self.assertEqual(result["syscalls"], 8)
                self.assertEqual(result["start_size"], 8 * len(check_elf.TARGETS[arch]["syscall"]))

    def test_rejects_wrong_elf_class(self):
        with self.assertRaisesRegex(check_elf.ElfError, "requires an ELF32"):
            check_elf.check_elf(build_elf("x86_64"), "arm")

    def test_rejects_wrong_machine(self):
        with self.assertRaisesRegex(check_elf.ElfError, "machine is 62"):
            check_elf.check_elf(build_elf("arm", machine=62), "arm")

    def test_rejects_dynamic_loader(self):
        with self.assertRaisesRegex(check_elf.ElfError, "PT_INTERP"):
            check_elf.check_elf(build_elf("x86_64", interp=True), "x86_64")

    def test_rejects_dynamic_section(self):
        with self.assertRaisesRegex(check_elf.ElfError, "PT_DYNAMIC"):
            check_elf.check_elf(build_elf("x86_64", dynamic=True), "x86_64")

    def test_rejects_non_executable_type(self):
        with self.assertRaisesRegex(check_elf.ElfError, "ET_EXEC"):
            check_elf.check_elf(build_elf("x86_64", elf_type=3), "x86_64")

    def test_rejects_entry_outside_text(self):
        text = check_elf.TARGETS["x86_64"]["syscall"] * 8
        with self.assertRaisesRegex(check_elf.ElfError, "outside .text"):
            check_elf.check_elf(
                build_elf("x86_64", text=text, entry=0x401000 + len(text)), "x86_64"
            )

    def test_rejects_non_executable_text(self):
        with self.assertRaisesRegex(check_elf.ElfError, "not marked executable"):
            check_elf.check_elf(build_elf("x86_64", text_flags=0x2), "x86_64")

    def test_rejects_missing_syscall_instruction(self):
        with self.assertRaisesRegex(check_elf.ElfError, "found 7"):
            check_elf.check_elf(
                build_elf("x86_64", text=check_elf.TARGETS["x86_64"]["syscall"] * 7),
                "x86_64",
            )

    def test_arm_syscall_pattern_must_be_aligned(self):
        pattern = check_elf.TARGETS["arm"]["syscall"]
        with self.assertRaisesRegex(check_elf.ElfError, "found 0"):
            check_elf.check_elf(build_elf("arm", text=b"\x00" + pattern * 8), "arm")

    def test_rejects_missing_start_symbol(self):
        with self.assertRaisesRegex(check_elf.ElfError, "no _start symbol"):
            check_elf.check_elf(build_elf("x86_64", include_start=False), "x86_64")

    def test_rejects_untyped_start_symbol(self):
        with self.assertRaisesRegex(check_elf.ElfError, "not an STT_FUNC"):
            check_elf.check_elf(build_elf("x86_64", sym_type=0), "x86_64")

    def test_rejects_unsized_start_symbol(self):
        with self.assertRaisesRegex(check_elf.ElfError, "size 0"):
            check_elf.check_elf(build_elf("arm", sym_size=0), "arm")

    def test_rejects_unknown_architecture(self):
        with self.assertRaisesRegex(check_elf.ElfError, "unknown architecture"):
            check_elf.check_elf(build_elf("x86_64"), "mips")

    def test_rejects_non_elf_bytes(self):
        with self.assertRaisesRegex(check_elf.ElfError, "not an ELF file"):
            check_elf.check_elf(b"not an ELF at all", "x86_64")

    def test_rejects_truncated_header(self):
        with self.assertRaisesRegex(check_elf.ElfError, "truncated ELF header"):
            check_elf.check_elf(build_elf("x86_64")[:40], "x86_64")

    def test_cli_reports_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.elf"
            good.write_bytes(build_elf("x86_64"))
            bad = Path(tmp) / "bad.elf"
            bad.write_bytes(b"not an ELF")
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = check_elf.main(["--arch", "x86_64", str(good), str(bad)])
        self.assertEqual(status, 1)
        self.assertIn("PASS", stdout.getvalue())
        self.assertIn("FAIL", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
