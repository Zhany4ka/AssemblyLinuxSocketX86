#!/usr/bin/env python3
"""Validate the structure of a built echo binary without running it.

The check answers a narrow question: is this file a statically linked Linux
executable for the expected architecture, built from the current sources?
It verifies the ELF identity, the absence of a program interpreter and
dynamic section, that the entry point lies in executable .text, that .text
contains the expected number of syscall instructions, and that _start is a
sized ELF function symbol at the entry point.

It does not and cannot prove that the program behaves correctly; run
test_echo.py on Linux or under an emulator for that.
"""

import argparse
import struct
import sys
from pathlib import Path

ELF_MAGIC = b"\x7fELF"
ELFCLASS32 = 1
ELFCLASS64 = 2
ELFDATA2LSB = 1
ET_EXEC = 2
PT_LOAD = 1
PT_DYNAMIC = 2
PT_INTERP = 3
SHT_SYMTAB = 2
SHT_NOBITS = 8
SHF_EXECINSTR = 0x4
STT_FUNC = 2

# Syscall instruction bytes per architecture and the number of syscalls used
# by the echo program: socket, setsockopt, bind, listen, accept, read, send
# (sendto on AArch64) and exit.
TARGETS = {
    "x86_64": {
        "elf_class": ELFCLASS64,
        "machine": 62,
        "syscall": b"\x0f\x05",
        "alignment": 1,
        "syscalls": 8,
    },
    "arm": {
        "elf_class": ELFCLASS32,
        "machine": 40,
        "syscall": b"\x00\x00\x00\xef",  # svc #0 in ARM mode
        "alignment": 4,
        "syscalls": 8,
    },
    "aarch64": {
        "elf_class": ELFCLASS64,
        "machine": 183,
        "syscall": b"\x01\x00\x00\xd4",  # svc #0
        "alignment": 4,
        "syscalls": 8,
    },
}


class ElfError(ValueError):
    """Raised when the file is not the expected static ELF executable."""


def _check(condition, message):
    if not condition:
        raise ElfError(message)


def _cstring(data, table_offset, table_size, name_offset):
    _check(name_offset < table_size, "section or symbol name is outside its string table")
    start = table_offset + name_offset
    end = data.find(b"\0", start, table_offset + table_size)
    _check(end != -1, "unterminated name in string table")
    return data[start:end].decode("utf-8", errors="replace")


def parse_elf(data):
    """Parse the header, program headers, sections and symbol table."""
    data = bytes(data)
    _check(len(data) >= 16 and data[:4] == ELF_MAGIC, "not an ELF file")
    elf_class = data[4]
    _check(elf_class in (ELFCLASS32, ELFCLASS64), f"unsupported ELF class {elf_class}")
    _check(data[5] == ELFDATA2LSB, "only little-endian ELF files are supported")
    header_size = 52 if elf_class == ELFCLASS32 else 64
    _check(len(data) >= header_size, "truncated ELF header")

    if elf_class == ELFCLASS32:
        fields = struct.unpack_from("<HHIIIIIHHHHHH", data, 16)
    else:
        fields = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    (
        e_type,
        e_machine,
        _e_version,
        e_entry,
        e_phoff,
        e_shoff,
        _e_flags,
        _e_ehsize,
        e_phentsize,
        e_phnum,
        e_shentsize,
        e_shnum,
        e_shstrndx,
    ) = fields

    expected_phentsize = 32 if elf_class == ELFCLASS32 else 56
    expected_shentsize = 40 if elf_class == ELFCLASS32 else 64
    _check(e_phentsize == expected_phentsize, f"unexpected program header size {e_phentsize}")
    _check(e_shentsize == expected_shentsize, f"unexpected section header size {e_shentsize}")
    _check(e_phnum > 0, "no program headers")
    _check(e_shnum > 0, "no section headers")
    _check(e_phoff + e_phnum * e_phentsize <= len(data), "program headers extend past end of file")
    _check(e_shoff + e_shnum * e_shentsize <= len(data), "section headers extend past end of file")

    program_types = set()
    for index in range(e_phnum):
        offset = e_phoff + index * e_phentsize
        p_type = struct.unpack_from("<I", data, offset)[0]
        program_types.add(p_type)

    raw_sections = []
    for index in range(e_shnum):
        offset = e_shoff + index * e_shentsize
        if elf_class == ELFCLASS32:
            sh = struct.unpack_from("<IIIIIIIIII", data, offset)
        else:
            sh = struct.unpack_from("<IIQQQQIIQQ", data, offset)
        raw_sections.append(sh)

    _check(0 <= e_shstrndx < len(raw_sections), "section name table index is out of range")
    shstr = raw_sections[e_shstrndx]
    shstr_offset, shstr_size = shstr[4], shstr[5]
    _check(shstr_offset + shstr_size <= len(data), "section name table extends past end of file")

    sections = {}
    for sh in raw_sections:
        name = _cstring(data, shstr_offset, shstr_size, sh[0])
        if sh[1] != SHT_NOBITS:
            _check(sh[4] + sh[5] <= len(data), f"section {name!r} extends past end of file")
        sections[name] = {
            "name": name,
            "type": sh[1],
            "flags": sh[2],
            "addr": sh[3],
            "offset": sh[4],
            "size": sh[5],
            "link": sh[6],
            "entsize": sh[9],
        }

    symbols = {}
    sym_size = 16 if elf_class == ELFCLASS32 else 24
    for section in sections.values():
        if section["type"] != SHT_SYMTAB:
            continue
        _check(section["entsize"] == sym_size, f"unexpected symbol size {section['entsize']}")
        _check(section["link"] < e_shnum, "symbol string table index is out of range")
        strtab = raw_sections[section["link"]]
        strtab_offset, strtab_size = strtab[4], strtab[5]
        _check(strtab_offset + strtab_size <= len(data), "symbol string table extends past end of file")
        _check(section["size"] % sym_size == 0, "symbol table size is not a multiple of the entry size")
        for index in range(section["size"] // sym_size):
            offset = section["offset"] + index * sym_size
            if elf_class == ELFCLASS32:
                st_name, st_value, st_size, st_info, _st_other, st_shndx = struct.unpack_from(
                    "<IIIBBH", data, offset
                )
            else:
                st_name, st_info, _st_other, st_shndx, st_value, st_size = struct.unpack_from(
                    "<IBBHQQ", data, offset
                )
            if index == 0 or st_name == 0:
                continue
            name = _cstring(data, strtab_offset, strtab_size, st_name)
            symbols.setdefault(name, []).append(
                {
                    "value": st_value,
                    "size": st_size,
                    "type": st_info & 0xF,
                    "bind": st_info >> 4,
                    "shndx": st_shndx,
                }
            )

    return {
        "class": elf_class,
        "type": e_type,
        "machine": e_machine,
        "entry": e_entry,
        "program_types": program_types,
        "sections": sections,
        "symbols": symbols,
        "data": data,
    }


def _count_syscalls(text, pattern, alignment):
    count = 0
    if alignment == 1:
        start = 0
        while True:
            found = text.find(pattern, start)
            if found == -1:
                return count
            count += 1
            start = found + len(pattern)
    for offset in range(0, len(text) - len(pattern) + 1, alignment):
        if text[offset : offset + len(pattern)] == pattern:
            count += 1
    return count


def check_elf(data, arch):
    """Validate ELF bytes for arch; return a summary dict or raise ElfError."""
    _check(arch in TARGETS, f"unknown architecture {arch!r}")
    target = TARGETS[arch]
    info = parse_elf(data)
    data = info["data"]

    _check(
        info["class"] == target["elf_class"],
        f"{arch} requires an ELF{'64' if target['elf_class'] == ELFCLASS64 else '32'} file, "
        f"found ELF{'64' if info['class'] == ELFCLASS64 else '32'}",
    )
    _check(
        info["machine"] == target["machine"],
        f"ELF machine is {info['machine']}, expected {target['machine']} for {arch}",
    )
    _check(
        info["type"] == ET_EXEC,
        f"ELF type is {info['type']}, expected ET_EXEC (2) for a static executable",
    )
    _check(PT_INTERP not in info["program_types"], "PT_INTERP is present; the binary is dynamically linked")
    _check(PT_DYNAMIC not in info["program_types"], "PT_DYNAMIC is present; the binary is not static")
    _check(PT_LOAD in info["program_types"], "no PT_LOAD program header")

    text = info["sections"].get(".text")
    _check(text is not None, "no .text section")
    _check(bool(text["flags"] & SHF_EXECINSTR), ".text is not marked executable")
    _check(
        text["addr"] <= info["entry"] < text["addr"] + text["size"],
        f"entry point {info['entry']:#x} is outside .text [{text['addr']:#x}, {text['addr'] + text['size']:#x})",
    )
    text_bytes = data[text["offset"] : text["offset"] + text["size"]]
    syscalls = _count_syscalls(text_bytes, target["syscall"], target["alignment"])
    _check(
        syscalls == target["syscalls"],
        f"expected {target['syscalls']} syscall instructions in .text, found {syscalls}",
    )

    starts = info["symbols"].get("_start", [])
    _check(bool(starts), "no _start symbol in the symbol table")
    functions = [symbol for symbol in starts if symbol["type"] == STT_FUNC]
    _check(bool(functions), "_start is not an STT_FUNC symbol (missing .type directive?)")
    start = functions[0]
    _check(
        start["value"] == info["entry"],
        f"_start is at {start['value']:#x} but the entry point is {info['entry']:#x}",
    )
    _check(start["size"] > 0, "_start has size 0 (missing .size directive?)")

    return {
        "arch": arch,
        "elf_class": info["class"],
        "entry": info["entry"],
        "text_size": text["size"],
        "syscalls": syscalls,
        "start_size": start["size"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arch", choices=sorted(TARGETS), required=True)
    parser.add_argument("files", nargs="+", metavar="ELF")
    args = parser.parse_args(argv)

    status = 0
    for name in args.files:
        try:
            data = Path(name).read_bytes()
        except OSError as error:
            print(f"FAIL {name}: cannot read: {error}", file=sys.stderr)
            status = 1
            continue
        try:
            result = check_elf(data, args.arch)
        except ElfError as error:
            print(f"FAIL {name}: {error}", file=sys.stderr)
            status = 1
            continue
        elf_name = "ELF64" if result["elf_class"] == ELFCLASS64 else "ELF32"
        print(
            f"PASS {name}: static {elf_name} {args.arch} executable, "
            f"entry {result['entry']:#x} in .text ({result['text_size']} bytes), "
            f"{result['syscalls']} syscall instructions, "
            f"_start function ({result['start_size']} bytes)"
        )
    return status


if __name__ == "__main__":
    raise SystemExit(main())
