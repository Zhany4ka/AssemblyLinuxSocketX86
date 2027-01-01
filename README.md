# AssemblySocket

A TCP echo example for Linux x86-64 and little-endian ARMv7. Each version binds to `127.0.0.1:4919`, accepts one connection, reads up to 1,024 bytes once, echoes the bytes it received, and exits. An empty connection receives an empty response. A socket or I/O error exits with status 1.

## Build

The sources use GNU assembler syntax. Use Zig to cross-compile both static executables without a C library.

```sh
zig cc -x assembler -nostdlib -static -fuse-ld=lld -target x86_64-linux-musl main.asm -o echo-x86_64
zig cc -x assembler -nostdlib -static -fuse-ld=lld -target arm-linux-musleabi ARM.asm -o echo-arm
```

## Check

Run the smoke test on Linux with Python 3.8 or later. The test covers binary data, an empty connection and the exit status when port 4919 is occupied.

```sh
python3 test_echo.py ./echo-x86_64
python3 test_echo.py qemu-arm ./echo-arm
```

On ARMv7 Linux, use `python3 test_echo.py ./echo-arm` to run the ARM binary directly.
