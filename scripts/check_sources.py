#!/usr/bin/env python3
"""Check the ABI constants and sockaddr_in layout in the assembly sources.

This is a source-level regression check that runs on any host:

* the .equ values for syscall numbers, socket constants and options match the
  Linux ABI tables for x86-64, ARM EABI and AArch64;
* every SYS_* constant that is declared is also used;
* the bytes emitted for ``address`` are a 16-byte AF_INET sockaddr_in for
  127.0.0.1:4919 with the port in network byte order;
* all sources agree on LISTEN_PORT and BUFFER_SIZE;
* README.md and test_echo.py mention the same port;
* each source keeps the .note.GNU-stack marker that asks for a non-executable
  stack.
"""

import argparse
import ast
import operator
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Expected Linux ABI values. Keep these tables in sync with the kernel
# headers named in the sources: asm-generic/unistd.h for x86-64, AArch64 and
# the ARM EABI socket calls, and the common socket option values.
ABI = {
    "main.asm": {
        "SYS_read": 0,
        "SYS_socket": 41,
        "SYS_accept": 43,
        "SYS_send": 46,
        "SYS_bind": 49,
        "SYS_listen": 50,
        "SYS_setsockopt": 54,
        "SYS_exit": 60,
        "AF_INET": 2,
        "SOCK_STREAM": 1,
        "SOL_SOCKET": 1,
        "SO_REUSEADDR": 2,
        "MSG_NOSIGNAL": 0x4000,
        "EINTR": 4,
        "LISTEN_PORT": 4919,
        "BUFFER_SIZE": 1024,
    },
    "ARM.asm": {
        "SYS_exit": 1,
        "SYS_read": 3,
        "SYS_socket": 281,
        "SYS_bind": 282,
        "SYS_listen": 284,
        "SYS_accept": 285,
        "SYS_send": 289,
        "SYS_setsockopt": 294,
        "AF_INET": 2,
        "SOCK_STREAM": 1,
        "SOL_SOCKET": 1,
        "SO_REUSEADDR": 2,
        "MSG_NOSIGNAL": 0x4000,
        "EINTR": 4,
        "LISTEN_PORT": 4919,
        "BUFFER_SIZE": 1024,
    },
    "aarch64.asm": {
        "SYS_read": 63,
        "SYS_exit": 93,
        "SYS_socket": 198,
        "SYS_bind": 200,
        "SYS_listen": 201,
        "SYS_accept": 202,
        "SYS_sendto": 206,
        "SYS_setsockopt": 208,
        "AF_INET": 2,
        "SOCK_STREAM": 1,
        "SOL_SOCKET": 1,
        "SO_REUSEADDR": 2,
        "MSG_NOSIGNAL": 0x4000,
        "EINTR": 4,
        "LISTEN_PORT": 4919,
        "BUFFER_SIZE": 1024,
    },
}

_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Invert: operator.invert}
_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitOr: operator.or_,
    ast.BitAnd: operator.and_,
    ast.BitXor: operator.xor,
}
_DIRECTIVE_WIDTHS = {".byte": 1, ".short": 2, ".hword": 2, ".word": 4, ".long": 4}
_ALIGNMENT_MARKERS = (".balign", ".align", ".p2align")


class SourceError(ValueError):
    """Raised when a source cannot be parsed."""


def strip_comment(line):
    result = line
    for marker in ("//", "#", "@"):
        index = result.find(marker)
        if index != -1:
            result = result[:index]
    return result


def eval_expr(expr, constants):
    """Evaluate a small integer expression using only the given constants."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as error:
        raise SourceError(f"cannot parse expression {expr!r}: {error.msg}") from None

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in constants:
                raise SourceError(f"unknown constant {node.id!r}")
            return constants[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](walk(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            return _BINARY[type(node.op)](walk(node.left), walk(node.right))
        raise SourceError(f"unsupported expression {expr!r}")

    return walk(tree)


def parse_constants(text):
    """Return the .equ/.set constants in definition order."""
    constants = {}
    pattern = re.compile(r"^\.(?:equ|set)\s+([A-Za-z_][A-Za-z0-9_]*)\s*,\s*(.+?)\s*$")
    for raw in text.splitlines():
        line = strip_comment(raw).strip()
        match = pattern.match(line)
        if not match:
            continue
        name, expr = match.group(1), match.group(2)
        constants[name] = eval_expr(expr, constants)
    return constants


def sockaddr_bytes(text, constants):
    """Assemble the directives of the ``address`` block into bytes."""
    lines = text.splitlines()
    start = None
    for index, raw in enumerate(lines):
        if raw.strip().startswith("address:"):
            start = index + 1
            break
    if start is None:
        raise SourceError("no address: label")
    data = bytearray()
    for raw in lines[start:]:
        stripped = strip_comment(raw).strip()
        if not stripped:
            continue
        if not raw[:1].isspace():
            break
        directive = stripped.split(None, 1)[0]
        if directive in _ALIGNMENT_MARKERS:
            break
        if not directive.startswith("."):
            break
        if directive not in _DIRECTIVE_WIDTHS and directive not in (".zero", ".skip", ".space"):
            raise SourceError(f"cannot decode {directive} inside the address block")
        arguments = stripped[len(directive):].strip()
        values = [value.strip() for value in arguments.split(",") if value.strip()]
        if directive in (".zero", ".skip", ".space"):
            if len(values) != 1:
                raise SourceError(f"{directive} expects one argument")
            data += bytes(eval_expr(values[0], constants))
            continue
        width = _DIRECTIVE_WIDTHS[directive]
        for value in values:
            number = eval_expr(value, constants)
            if not -(1 << (8 * width - 1)) <= number < (1 << (8 * width)):
                raise SourceError(f"value {number} does not fit in {directive}")
            data += (number & ((1 << (8 * width)) - 1)).to_bytes(width, "little")
    return bytes(data)


def _expected_sockaddr(port):
    return struct.pack("<H", 2) + struct.pack(">H", port) + bytes([127, 0, 0, 1]) + bytes(8)


def check_repository(root=ROOT):
    """Return a list of problems; an empty list means all checks pass."""
    root = Path(root)
    problems = []
    parsed = {}

    for name, expected in ABI.items():
        path = root / name
        if not path.is_file():
            problems.append(f"{name}: file is missing")
            continue
        text = path.read_text(encoding="utf-8")
        try:
            constants = parse_constants(text)
        except SourceError as error:
            problems.append(f"{name}: {error}")
            continue
        parsed[name] = (text, constants)

        for symbol, value in expected.items():
            if symbol not in constants:
                problems.append(f"{name}: missing .equ {symbol}")
            elif constants[symbol] != value:
                problems.append(
                    f"{name}: {symbol} is {constants[symbol]}, expected {value}"
                )

        for symbol in constants:
            if symbol.startswith("SYS_") and len(re.findall(rf"\b{re.escape(symbol)}\b", text)) < 2:
                problems.append(f"{name}: {symbol} is defined but never used")

        try:
            address = sockaddr_bytes(text, constants)
        except SourceError as error:
            problems.append(f"{name}: cannot read sockaddr_in: {error}")
        else:
            expected_address = _expected_sockaddr(expected["LISTEN_PORT"])
            if address != expected_address:
                problems.append(
                    f"{name}: sockaddr_in bytes are {address.hex()}, "
                    f"expected {expected_address.hex()} "
                    "(AF_INET, 127.0.0.1, port in network byte order, 8 zero bytes)"
                )

        if ".section .note.GNU-stack" not in text:
            problems.append(f"{name}: missing .note.GNU-stack section")

    ports = {name: values[1].get("LISTEN_PORT") for name, values in parsed.items()}
    buffers = {name: values[1].get("BUFFER_SIZE") for name, values in parsed.items()}
    if len(set(ports.values())) > 1:
        problems.append(f"sources disagree on LISTEN_PORT: {ports}")
    if len(set(buffers.values())) > 1:
        problems.append(f"sources disagree on BUFFER_SIZE: {buffers}")
    port = ABI["main.asm"]["LISTEN_PORT"]

    readme = root / "README.md"
    endpoint = f"127.0.0.1:{port}"
    if not readme.is_file():
        problems.append("README.md: file is missing")
    elif endpoint not in readme.read_text(encoding="utf-8"):
        problems.append(f"README.md: does not mention {endpoint}")

    harness = root / "test_echo.py"
    if not harness.is_file():
        problems.append("test_echo.py: file is missing")
    else:
        text = harness.read_text(encoding="utf-8")
        match = re.search(
            r"^ADDRESS\s*=\s*\(\s*[\"']([^\"']+)[\"']\s*,\s*(\d+)\s*\)",
            text,
            re.MULTILINE,
        )
        if match is None:
            problems.append("test_echo.py: cannot find the ADDRESS constant")
        elif (match.group(1), int(match.group(2))) != ("127.0.0.1", port):
            problems.append(
                f"test_echo.py: ADDRESS is {match.group(1)}:{match.group(2)}, "
                f"expected 127.0.0.1:{port}"
            )

    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    problems = check_repository(args.root)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"PASS: ABI constants, sockaddr_in layout, port settings and GNU-stack "
        f"notes are consistent in {len(ABI)} sources"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
