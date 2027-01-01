import socket
import subprocess
import sys
import time


ADDRESS = ("127.0.0.1", 4919)


def connect_when_ready(server):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise AssertionError(f"Echo program exited before connecting: {server.returncode}")
        try:
            return socket.create_connection(ADDRESS, timeout=0.2)
        except ConnectionRefusedError:
            time.sleep(0.02)
    raise AssertionError(f"Echo program did not listen on {ADDRESS}")


def check_echo(command, payload):
    with subprocess.Popen(command) as server:
        try:
            with connect_when_ready(server) as client:
                client.settimeout(5)
                client.sendall(payload)
                client.shutdown(socket.SHUT_WR)
                with client.makefile("rb") as response:
                    echoed = response.read()
            if echoed != payload:
                raise AssertionError(f"Expected {payload!r}, received {echoed!r}")
            if server.wait(timeout=5) != 0:
                raise AssertionError(f"Echo program exited with {server.returncode}")
        finally:
            if server.poll() is None:
                server.kill()


def check_occupied_port(command):
    with socket.socket() as occupied:
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        occupied.bind(ADDRESS)
        occupied.listen()
        result = subprocess.run(command, timeout=5, check=False)
        if result.returncode != 1:
            raise AssertionError(f"Expected exit status 1 for occupied port, got {result.returncode}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python3 test_echo.py PROGRAM [PROGRAM_ARGS...]")

    server_command = sys.argv[1:]
    check_occupied_port(server_command)
    check_echo(server_command, b"echo\x00\xff\n")
    check_echo(server_command, b"")
    print("PASS: occupied port, binary echo, and empty connection")
