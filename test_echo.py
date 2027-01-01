"""Black-box smoke tests for the assembly echo servers.

Run on Linux (or through an emulator such as qemu-arm or qemu-aarch64):

    python3 test_echo.py [--timeout SECONDS] PROGRAM [PROGRAM_ARGS...]

The program under test must bind 127.0.0.1:4919. The tests start it, connect
as a client, and compare the bytes that come back.
"""

import socket
import subprocess
import sys
import time

ADDRESS = ("127.0.0.1", 4919)
DEFAULT_TIMEOUT = 5.0
CONNECT_INTERVAL = 0.02
PAYLOADS = (
    b"echo\x00\xff\n",   # binary data, including NUL and 0xff
    b"",                  # empty connection
    b"x",                 # one byte
    b"A" * 1024,          # exactly one buffer
    b"B" * 1025,          # one byte more than one buffer
    b"I" * 4096,          # several buffers
)
CHUNKED_PAYLOAD = (b"first chunk\n", b"second chunk\x00", b"last chunk\n")


def connect_when_ready(server, address=ADDRESS, timeout=DEFAULT_TIMEOUT):
    """Connect to address, polling until the echo program accepts or exits."""
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise AssertionError(
                f"Echo program exited before connecting: {server.returncode}"
            )
        try:
            return socket.create_connection(address, timeout=0.2)
        except (ConnectionRefusedError, ConnectionResetError, TimeoutError) as error:
            last_error = error
            time.sleep(CONNECT_INTERVAL)
    detail = f" (last error: {last_error})" if last_error is not None else ""
    raise AssertionError(f"Echo program did not listen on {address}{detail}")


def _exchange_echo(command, chunks, address, timeout):
    """Start the echo program, send chunks, and require an exact echo."""
    payload = b"".join(chunks)
    with subprocess.Popen(command) as server:
        try:
            try:
                with connect_when_ready(
                    server, address=address, timeout=timeout
                ) as client:
                    client.settimeout(timeout)
                    for index, chunk in enumerate(chunks):
                        client.sendall(chunk)
                        if index + 1 < len(chunks):
                            time.sleep(CONNECT_INTERVAL)
                    client.shutdown(socket.SHUT_WR)
                    with client.makefile("rb") as response:
                        echoed = response.read()
            except TimeoutError:
                raise AssertionError(
                    f"Echo program did not finish the exchange within {timeout} seconds"
                ) from None
            except ConnectionError as error:
                raise AssertionError(
                    f"Connection to the echo program failed: {error}"
                ) from None
            if echoed != payload:
                raise AssertionError(f"Expected {payload!r}, received {echoed!r}")
            try:
                status = server.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                raise AssertionError(
                    f"Echo program did not exit within {timeout} seconds "
                    "after the connection closed"
                ) from None
            if status != 0:
                raise AssertionError(f"Echo program exited with {status}")
        finally:
            if server.poll() is None:
                server.kill()
            server.wait()


def check_echo(command, payload, address=ADDRESS, timeout=DEFAULT_TIMEOUT):
    """Send payload in one write and require the program to echo it exactly."""
    _exchange_echo(command, [payload], address, timeout)


def check_chunked_echo(command, chunks, address=ADDRESS, timeout=DEFAULT_TIMEOUT):
    """Send chunks with pauses so the program has to read more than once."""
    _exchange_echo(command, list(chunks), address, timeout)


def check_occupied_port(command, address=ADDRESS, timeout=DEFAULT_TIMEOUT):
    """Require exit status 1 when another socket already listens on address."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        occupied.bind(address)
        occupied.listen()
        try:
            result = subprocess.run(command, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise AssertionError(
                f"Echo program did not exit within {timeout} seconds "
                f"while {address} was occupied"
            ) from None
        if result.returncode != 1:
            raise AssertionError(
                f"Expected exit status 1 for occupied port, got {result.returncode}"
            )


def check_all(command, address=ADDRESS, timeout=DEFAULT_TIMEOUT):
    """Run every smoke test against command."""
    check_occupied_port(command, address=address, timeout=timeout)
    for payload in PAYLOADS:
        check_echo(command, payload, address=address, timeout=timeout)
    check_chunked_echo(command, CHUNKED_PAYLOAD, address=address, timeout=timeout)


USAGE = "Usage: python3 test_echo.py [--timeout SECONDS] PROGRAM [PROGRAM_ARGS...]"


def parse_timeout(args):
    """Pop an optional leading --timeout option; return (timeout, program args)."""
    timeout = DEFAULT_TIMEOUT
    args = list(args)
    while args:
        option = args[0]
        if option == "--timeout":
            if len(args) < 2:
                raise ValueError("--timeout requires a value")
            value = args[1]
            del args[:2]
        elif option.startswith("--timeout="):
            value = option.partition("=")[2]
            del args[0]
        else:
            break
        try:
            timeout = float(value)
        except ValueError:
            raise ValueError(f"invalid timeout {value!r}") from None
        if not timeout > 0:
            raise ValueError(f"timeout must be positive, got {value!r}")
    return timeout, args


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        timeout, args = parse_timeout(args)
    except ValueError as error:
        print(f"{USAGE}\n{error}", file=sys.stderr)
        return 2
    if not args:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        check_all(args, timeout=timeout)
    except AssertionError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"FAIL: cannot run {args[0]!r}: {error}", file=sys.stderr)
        return 1
    print(
        f"PASS: occupied port, {len(PAYLOADS)} payload shapes, and chunked echo"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
