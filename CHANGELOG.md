# Changelog

Notable changes to the echo examples and their tooling.

## Unreleased

### Added

- `aarch64.asm`: a third echo server for little-endian Linux AArch64, using the
  asm-generic syscall numbers and `sendto(2)` for the connected socket.
- `scripts/check_elf.py`: verifies that a built binary is a static ELF for the
  expected architecture with an entry point in executable `.text`, eight
  syscall instructions and a sized `_start` function symbol.
- `scripts/check_sources.py`: verifies the `.equ` syscall and socket tables
  against the Linux ABI, the `sockaddr_in` byte layout, port agreement between
  sources, README and `test_echo.py`, and the `.note.GNU-stack` marker.
- `scripts/check.ps1` and `scripts/check.sh`: build all three targets and run
  the ELF check, the source check and the unit tests.
- `Makefile` with `build`, `check*`, `integration` and `clean` targets.
- Python unit tests: fake-server tests for the echo harness, and synthetic or
  mutated inputs for both checkers.
- `--timeout SECONDS` / `--timeout=SECONDS` option for `test_echo.py`.

### Changed

- The x86-64 and ARMv7 servers now echo in a loop until the client shuts down
  its write side, so payloads larger than the 1,024-byte buffer are echoed
  completely. An empty connection still receives an empty response.
- The x86-64 example uses `send(2)` instead of `sendto(2)` with a NULL
  destination for the connected socket, matching the ARMv7 example.
- Syscall numbers, socket constants, `EINTR`, the port and the buffer size are
  named `.equ` symbols in all three sources; the port bytes are derived from
  `LISTEN_PORT`.
- The ARMv7 literal pool is pinned with `.ltorg` and both original entry
  points carry `.type`/`.size` metadata.
- `test_echo.py` sends a larger and more varied payload set, supports chunked
  sends, waits for process exit with a clear failure message, and reports
  timeouts and connection resets as assertion failures.
- `README.md` documents the three targets, build and run commands, the check
  tooling, syscall tables for each ABI, the `sockaddr_in` layout, limits and
  verification status.
- `.gitignore` covers `build/`, the echo binary names and Python caches;
  `.gitattributes` keeps text files at LF line endings on Windows checkouts.

### Fixed

- On hosts that do not refuse a closed loopback port immediately, the harness
  treated the connect timeout as an unhandled error instead of retrying until
  the readiness deadline. Connect timeouts are now retried.
- A server that stops responding mid-exchange is reported as a failed test
  assertion rather than leaking a raw socket timeout.
- Running the harness without a program now exits with status 2 and a usage
  message (previously a `SystemExit` with the message as its text).

### Verification

- Assembling all three targets, the ELF and source checks, and all Python unit
  tests pass on the development host with Zig 0.15.2 and Python 3.14.
- The resulting Linux executables were not run on the development host (no
  Linux kernel, WSL distribution or qemu available); see
  [Verification status](README.md#verification-status).
