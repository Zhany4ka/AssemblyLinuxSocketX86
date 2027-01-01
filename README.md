# AssemblySocket

A TCP echo server for Linux written directly in GNU assembler, with no C
runtime. Three implementations are kept side by side:

| Source | Target | Notes |
| --- | --- | --- |
| `main.asm` | x86-64 | Intel syntax, Linux x86-64 syscall ABI |
| `ARM.asm` | ARMv7-A, 32-bit little-endian | unified syntax, ARM EABI syscalls |
| `aarch64.asm` | AArch64, little-endian | `asm-generic` syscalls, `sendto(2)` for sending |

Each server binds `127.0.0.1:4919`, sets `SO_REUSEADDR`, listens with a
backlog of one, accepts one connection, and then echoes data until the client
shuts down its write side (EOF). It exits with status 0 after EOF. An empty
connection receives an empty response, and the server exits 0. A socket or
I/O error exits with status 1.

Data is echoed in chunks of at most 1,024 bytes: the server reads one chunk,
writes it back completely (looping on partial sends), and then reads the
next chunk. Payloads larger than the buffer are therefore echoed completely,
not truncated. `accept`, `read` and `send`/`sendto` are retried after
`EINTR`; sends use `MSG_NOSIGNAL` so a peer that has already closed cannot
kill the server with `SIGPIPE`.

## Repository layout

| Path | Purpose |
| --- | --- |
| `main.asm`, `ARM.asm`, `aarch64.asm` | the three echo servers |
| `test_echo.py` | black-box smoke test that runs a built server on Linux |
| `tests/` | Python unit tests for the test harness and the check scripts |
| `scripts/check.ps1`, `scripts/check.sh` | build the examples and run all host-side checks |
| `scripts/check_elf.py` | validates the structure of a built ELF without running it |
| `scripts/check_sources.py` | validates ABI constants and the `sockaddr_in` layout in the sources |
| `Makefile` | convenience targets around the same steps |
| `CHANGELOG.md` | history of changes to the examples and tooling |

## Requirements

* [Zig](https://ziglang.org/) 0.15.x — the commands below were tested with
  Zig 0.15.2. Zig's clang-based assembler and linker are enough; no system
  binutils, libc or cross toolchain is required.
* Python 3.8 or later for the checks. Only the standard library is used.
* To *run* the programs: Linux for x86-64, or Linux with `qemu-arm` /
  `qemu-aarch64` user-mode emulation for the other two targets.

## Build

From the repository root:

```sh
mkdir -p build
zig cc -x assembler -nostdlib -static -target x86_64-linux-musl main.asm -o build/echo-x86_64
zig cc -x assembler -nostdlib -static -target arm-linux-musleabi ARM.asm -o build/echo-armv7
zig cc -x assembler -nostdlib -static -target aarch64-linux-musl aarch64.asm -o build/echo-aarch64
```

The outputs are static executables with no dynamic loader. The build/
directory is ignored by git.

## Run

On a Linux x86-64 machine:

```sh
./build/echo-x86_64
```

The other two targets need user-mode emulation unless you are already on a
matching Linux machine:

```sh
qemu-arm ./build/echo-armv7
qemu-aarch64 ./build/echo-aarch64
```

The server listens only on `127.0.0.1:4919` and handles one connection per
process. You can test it from another terminal, for example:

```sh
printf 'hello\n' | nc 127.0.0.1 4919
```

## Test a running binary

`test_echo.py` starts the program, waits for it to listen, connects as a
client and compares the bytes that come back. Run it on Linux, or pass an
emulator prefix as part of the command:

```sh
python3 test_echo.py ./build/echo-x86_64
python3 test_echo.py qemu-arm ./build/echo-armv7
python3 test_echo.py qemu-aarch64 ./build/echo-aarch64
```

The program under test must bind `127.0.0.1:4919`. The default timeout for
readiness, reading the response and process exit is 5 seconds; use
`--timeout SECONDS` (or `--timeout=SECONDS`) before the program for slow
emulators:

```sh
python3 test_echo.py --timeout 20 qemu-arm ./build/echo-armv7
```

The smoke test covers:

* exit status 1 when another socket already listens on port 4919;
* binary data (NUL and `0xff` bytes), an empty connection and a single byte;
* payloads of exactly 1,024 bytes, 1,025 bytes and 4,096 bytes;
* a chunked send with pauses, which forces the server to read more than once;
* exit status 0 after the client closes its write side.

`tests/` contains unit tests that do not need the Linux binaries. The echo
harness tests use small Python stand-in servers and run on Windows as well.

## Check without running the binaries

`scripts/check.ps1` (Windows PowerShell 5.1+ or PowerShell 7+) and
`scripts/check.sh` (POSIX shell) assemble all three targets with Zig, run the
ELF checker on each binary, run the source ABI checker and run all Python
unit tests. Neither script runs the resulting Linux binaries; that is what
`test_echo.py` is for.

```powershell
# Zig and Python are located through ZIG/PYTHON or the -Zig/-Python parameters;
# pass -Python python when that is the interpreter name on your host.
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1
```

```sh
ZIG=/path/to/zig PYTHON=python3 scripts/check.sh
```

With GNU make installed, the same steps are available as `make check`
(`make build`, `make check-elf`, `make check-sources`, `make check-unit`,
`make clean` are separate targets).

What the checks verify:

* **`scripts/check_elf.py`** — the file is a little-endian ELF executable for
  the expected architecture (`x86-64`, 32-bit ARM or AArch64), has no
  `PT_INTERP` and no `PT_DYNAMIC`, has its entry point inside executable
  `.text`, contains exactly eight syscall instructions in `.text`, and has a
  sized `STT_FUNC` symbol `_start` at the entry point.
* **`scripts/check_sources.py`** — the `.equ` tables match Linux syscall
  numbers and socket constants for each architecture; declared `SYS_*`
  constants are used; the `address` block assembles to the 16-byte
  `sockaddr_in` for `127.0.0.1:4919` with the port in network byte order;
  all sources agree on the port and buffer size; `README.md` and
  `test_echo.py` mention the same endpoint; and each source keeps the
  `.note.GNU-stack` marker.
* **`tests/test_check_elf.py`** — synthetic ELF files exercise the ELF
  checker's acceptance and rejection paths.
* **`tests/test_check_sources.py`** — mutated copies of the real sources
  exercise every reported problem in the source checker.
* **`tests/test_echo_harness.py`** — Python fake servers exercise the echo
  test harness, including single-read, wrong-output, stalled, resetting and
  early-exit stand-ins.

The unit tests can also be run directly:

```sh
python3 -m unittest discover -s tests -p "test_*.py"
```

## Syscall ABI

The syscall numbers used by the examples:

| Operation | x86-64 | ARMv7 EABI | AArch64 |
| --- | ---: | ---: | ---: |
| `read` | 0 | 3 | 63 |
| `send` | 46 | 289 | — (no separate call) |
| `sendto` | — | — | 206 |
| `exit` | 60 | 1 | 93 |
| `socket` | 41 | 281 | 198 |
| `bind` | 49 | 282 | 200 |
| `listen` | 50 | 284 | 201 |
| `accept` | 43 | 285 | 202 |
| `setsockopt` | 54 | 294 | 208 |

Calling conventions:

* **x86-64** — syscall number in `rax`, arguments in `rdi`, `rsi`, `rdx`,
  `r10`, `r8`, `r9`; `syscall`; result in `rax`. The `syscall` instruction
  clobbers `rcx` and `r11`, so the code keeps its state in `r12`–`r15`.
* **ARMv7 EABI** — syscall number in `r7`, arguments in `r0`–`r4`; `svc #0`;
  result in `r0`.
* **AArch64** — syscall number in `x8`, arguments in `x0`–`x5`; `svc #0`;
  result in `x0`.

On all three targets a result in `[-4095, -1]` is `-errno`; the examples
treat a negative result as failure and compare against `-EINTR` (`-4`) for
the retryable calls. Socket constants: `AF_INET` 2, `SOCK_STREAM` 1,
`SOL_SOCKET` 1, `SO_REUSEADDR` 2, `MSG_NOSIGNAL` 0x4000, `EINTR` 4.
AArch64 has no `send(2)` in `asm-generic/unistd.h`, so it uses `sendto(2)`
with a NULL destination and zero address length.

The address structure is the classic 16-byte `sockaddr_in`, stored on a
little-endian host:

| Offset | Size | Value |
| ---: | ---: | --- |
| 0 | 2 | `sin_family` = 2 (`AF_INET`), little-endian: `02 00` |
| 2 | 2 | `sin_port` = 4919 in network byte order: `13 37` |
| 4 | 4 | `sin_addr` = 127.0.0.1: `7f 00 00 01` |
| 8 | 8 | `sin_zero` padding, all zero |

## Limits and security notes

* IPv4 loopback only; there is no IPv6 support and the address is not
  configurable.
* One client connection per process, then the process exits. It is an
  example, not a general-purpose server.
* There are no read/write timeouts: a client that connects and then neither
  sends nor closes keeps the server blocked in `read` indefinitely. Stop it
  with Ctrl-C or a signal.
* There is no authentication, encryption or access control. Because it binds
  to loopback only, that is acceptable for a local demo but not for exposing
  the port beyond the host.
* Every error collapses to exit status 1; the program prints nothing.
* At most 1,024 bytes of client data are buffered at a time, and nothing is
  persisted. `SO_REUSEADDR` allows quick restarts after a previous instance
  exits.

## Verification status

Verified on the development host (Windows, Zig 0.15.2, Python 3.14):

* all three `.asm` files assemble and link statically with the commands
  shown above, and `scripts/check_elf.py` accepts the resulting binaries
  (x86-64, ARMv7 and AArch64);
* `scripts/check_sources.py` passes on the repository sources;
* all Python unit tests pass, including the test-harness tests against
  Python fake servers;
* `scripts/check.ps1` and `scripts/check.sh` (the latter under Git Bash for
  Windows) run end to end with all checks passing.

**Not verified:** the built Linux binaries were not executed on the
development host — there is no Linux kernel, WSL distribution or qemu
available there. Runtime behavior (echo, exit status, readiness) is therefore
covered by code review and by `test_echo.py`'s tests against Python
reference servers, not by running these ELF files. Run `test_echo.py` on
Linux or under qemu to verify the binaries themselves. `make check` was not
executed locally because `make` is not installed on the development host;
its targets mirror the verified scripts.
