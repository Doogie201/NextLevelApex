"""Opt-in, low-rate proofs on private high ports; never disturb the live stack.

The external DoT endpoints are replaced by local TCP DNS stubs for behavior
tests. A separate startup check parses the exact TLS options without sending
queries. No test sends public plaintext DNS or floods a live resolver.
"""

from __future__ import annotations

import contextlib
import os
import socket
import socketserver
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get("NLX_COREDNS_BINARY", "/opt/homebrew/bin/coredns"))
FRONTDOOR = ROOT / "assets/coredns/Corefile-frontdoor"
USER_FRONT = ROOT / "assets/coredns/Corefile.j2"
pytestmark = pytest.mark.skipif(
    os.environ.get("NLX_RUN_ISOLATED_DNS_TESTS") != "1" or not BINARY.is_file(),
    reason="set NLX_RUN_ISOLATED_DNS_TESTS=1 with CoreDNS installed for local proofs",
)


def _ports(count: int) -> list[int]:
    with contextlib.ExitStack() as stack:
        reservations = [
            stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            for _ in range(count)
        ]
        for reservation in reservations:
            reservation.bind(("127.0.0.1", 0))
        return [int(reservation.getsockname()[1]) for reservation in reservations]


def _read_exact(stream: socket.socket, size: int) -> bytes:
    result = b""
    while len(result) < size:
        part = stream.recv(size - len(result))
        if not part:
            raise EOFError
        result += part
    return result


class _DNSHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        server = self.server
        assert isinstance(server, _DNSServer)
        server.connections += 1
        self.request.settimeout(1)
        while not server.stopped.is_set():
            try:
                length = struct.unpack("!H", _read_exact(self.request, 2))[0]
                query = _read_exact(self.request, length)
            except TimeoutError:
                continue
            except (OSError, EOFError):
                return
            index = 12
            labels = []
            while query[index]:
                size = query[index]
                labels.append(query[index + 1 : index + size + 1].decode("ascii"))
                index += size + 1
            name = ".".join(labels)
            question = query[12 : index + 5]
            if name:
                server.queries.append(name)
            if server.mode == "silent":
                server.stopped.wait(3)
                return
            if server.delay:
                server.stopped.wait(server.delay)
            rcode = int(server.mode) if isinstance(server.mode, int) else 0
            address = server.mode if isinstance(server.mode, str) else None
            answer = b""
            if address:
                answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton(address)
            response = (
                query[:2]
                + struct.pack("!HHHHH", 0x8180 | rcode, 1, bool(answer), 0, 0)
                + question
                + answer
            )
            try:
                self.request.sendall(struct.pack("!H", len(response)) + response)
            except OSError:
                return


class _DNSServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def __init__(self, port: int, mode: str | int, delay: float = 0) -> None:
        self.mode = mode
        self.delay = delay
        self.connections = 0
        self.queries: list[str] = []
        self.stopped = threading.Event()
        super().__init__(("127.0.0.1", port), _DNSHandler)


@contextlib.contextmanager
def _stub(port: int, mode: str | int, delay: float = 0):
    server = _DNSServer(port, mode, delay)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield server
    finally:
        server.stopped.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextlib.contextmanager
def _coredns(path: Path, config: str, port: int):
    path.write_text(config, encoding="utf-8")
    process = subprocess.Popen(
        [str(BINARY), "-quiet", "-conf", str(path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for _ in range(40):
            assert process.poll() is None, process.stderr.read() if process.stderr else ""
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.05):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise AssertionError("isolated CoreDNS did not start")
        yield process
    finally:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        if process.stderr:
            process.stderr.close()


def _front_config(front: int, user: int, dnscrypt: int, dot1: int, dot2: int) -> str:
    return (
        FRONTDOOR.read_text(encoding="utf-8")
        .replace(".:53 {", f".:{front} {{", 1)
        .replace("bind 127.0.0.2", "bind 127.0.0.1", 1)
        .replace("127.0.0.1:15053", f"127.0.0.1:{user}")
        .replace("127.0.0.1:5053", f"127.0.0.1:{dnscrypt}")
        .replace("tls://1.1.1.1", f"127.0.0.1:{dot1}")
        .replace("tls://1.0.0.1", f"127.0.0.1:{dot2}")
    )


def _user_config(user: int, pihole: int) -> str:
    return (
        USER_FRONT.read_text(encoding="utf-8")
        .replace("{{ LISTEN_PORT }}", str(user))
        .replace("{{ LISTEN_ADDRESS }}", "127.0.0.1")
        .replace("{{ PIHOLE_UPSTREAM }}", f"127.0.0.1:{pihole}")
    )


def _query(port: int, name: str) -> tuple[int, bytes, float]:
    query = (
        struct.pack("!HHHHHH", 12345, 0x0100, 1, 0, 0, 0)
        + b"".join(bytes([len(label)]) + label.encode("ascii") for label in name.split("."))
        + b"\x00"
        + struct.pack("!HH", 1, 1)
    )
    started = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(7)
        client.sendto(query, ("127.0.0.1", port))
        response = client.recv(4096)
    elapsed = time.monotonic() - started
    # Keep client queries below one per second, including across test cases.
    time.sleep(max(0, 1.02 - elapsed))
    return response[3] & 15, response, elapsed


def test_exact_tls_options_parse_without_querying_external_endpoints(tmp_path: Path) -> None:
    front, user, pihole = _ports(3)
    canonical = FRONTDOOR.read_text(encoding="utf-8")
    isolated = canonical.replace(".:53 {", f".:{front} {{", 1).replace(
        "bind 127.0.0.2", "bind 127.0.0.1", 1
    )
    with _coredns(tmp_path / "root.Corefile", isolated, front):
        pass
    with _coredns(tmp_path / "user.Corefile", _user_config(user, pihole), user):
        pass


@pytest.mark.parametrize(
    ("pihole_mode", "dnscrypt_mode", "dot_mode", "expected_rcode", "expected_leg"),
    [
        ("0.0.0.0", "9.9.9.9", "8.8.4.4", 0, "pihole"),
        (3, "9.9.9.9", "8.8.4.4", 3, "pihole"),
        (5, "9.9.9.9", "8.8.4.4", 0, "dnscrypt"),
        (2, "9.9.9.9", "8.8.4.4", 0, "dnscrypt"),
        (2, 2, "8.8.4.4", 0, "dot"),
        (2, 2, 2, 2, "dot"),
        (5, 5, 5, 5, "dot"),
        ("silent", "9.9.9.9", "8.8.4.4", 0, "dnscrypt"),
    ],
)
def test_low_rate_fallback_preserves_blocks_and_advances_only_failures(
    tmp_path: Path, pihole_mode, dnscrypt_mode, dot_mode, expected_rcode, expected_leg
) -> None:
    front, user, pihole, dnscrypt, dot1, dot2 = _ports(6)
    name = "isolated-fallback.example.com"
    with contextlib.ExitStack() as stack:
        primary = stack.enter_context(_stub(pihole, pihole_mode))
        recovery = stack.enter_context(_stub(dnscrypt, dnscrypt_mode))
        encrypted = stack.enter_context(_stub(dot1, dot_mode))
        unused = stack.enter_context(_stub(dot2, dot_mode))
        stack.enter_context(_coredns(tmp_path / "user", _user_config(user, pihole), user))
        stack.enter_context(
            _coredns(tmp_path / "root", _front_config(front, user, dnscrypt, dot1, dot2), front)
        )
        rcode, response, elapsed = _query(front, name)
        assert rcode == expected_rcode
        assert elapsed < 3, f"fallback took {elapsed:.3f}s"
        assert primary.queries.count(name) == 1
        assert recovery.queries.count(name) == (expected_leg != "pihole")
        assert encrypted.queries.count(name) == (expected_leg == "dot")
        assert unused.queries.count(name) == 0
        if pihole_mode == "0.0.0.0":
            assert response[-4:] == socket.inet_aton("0.0.0.0")
        print(f"modes={pihole_mode}/{dnscrypt_mode}/{dot_mode}: {elapsed:.3f}s")


def test_absent_local_endpoints_advance_to_final_stage(tmp_path: Path) -> None:
    front, absent_user, absent_dnscrypt, dot1, dot2 = _ports(5)
    with (
        _stub(dot1, "8.8.4.4") as encrypted,
        _coredns(
            tmp_path / "root",
            _front_config(front, absent_user, absent_dnscrypt, dot1, dot2),
            front,
        ),
    ):
        rcode, response, elapsed = _query(front, "absent-locals.example.com")
        assert rcode == 0 and response[-4:] == socket.inet_aton("8.8.4.4")
        assert encrypted.queries.count("absent-locals.example.com") == 1
        assert elapsed < 3
        print(f"absent local sockets: {elapsed:.3f}s")


def test_two_silent_local_endpoints_reach_final_stage_within_probe_budget(tmp_path: Path) -> None:
    front, user, dnscrypt, dot1, dot2 = _ports(5)
    name = "silent-local-endpoints.example.com"
    with contextlib.ExitStack() as stack:
        primary = stack.enter_context(_stub(user, "silent"))
        recovery = stack.enter_context(_stub(dnscrypt, "silent"))
        encrypted = stack.enter_context(_stub(dot1, "8.8.4.4"))
        stack.enter_context(
            _coredns(tmp_path / "root", _front_config(front, user, dnscrypt, dot1, dot2), front)
        )
        rcode, response, elapsed = _query(front, name)
        assert rcode == 0 and response[-4:] == socket.inet_aton("8.8.4.4")
        assert primary.queries.count(name) == 1
        assert recovery.queries.count(name) == 1
        assert encrypted.queries.count(name) == 1
        assert elapsed < 4
        print(f"two silent local TCP sockets: {elapsed:.3f}s")


def test_healthy_local_tcp_connections_are_reused(tmp_path: Path) -> None:
    front, user, pihole, dnscrypt, dot1, dot2 = _ports(6)
    with (
        _stub(pihole, "9.9.9.9") as primary,
        _coredns(tmp_path / "user", _user_config(user, pihole), user),
        _coredns(tmp_path / "root", _front_config(front, user, dnscrypt, dot1, dot2), front),
    ):
        for number in (1, 2):
            rcode, _, _ = _query(front, f"reuse-{number}.example.com")
            assert rcode == 0
        assert primary.connections == 1
        assert primary.queries == ["reuse-1.example.com", "reuse-2.example.com"]
