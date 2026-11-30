"""Public TCP integration tests for the production bridge, built without MFC."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "a1" * 32


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / "bridge-host")
        subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-ISource", "Source/LocalAgentBridge.cpp",
                        "tests/local_bridge_host.cpp", "-o", cls.host],
                       cwd=ROOT, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def start(self, port=None, token=TOKEN):
        if port is None:
            with socket.socket() as reserve:
                reserve.bind(("127.0.0.1", 0))
                port = reserve.getsockname()[1]
        env = dict(os.environ)
        env.pop("DNFT_BRIDGE_PORT", None)
        env.pop("DNFT_BRIDGE_TOKEN", None)
        if port is not False:
            env["DNFT_BRIDGE_PORT"] = str(port)
        if token is not None:
            env["DNFT_BRIDGE_TOKEN"] = token
        process = subprocess.Popen([self.host], env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, process)
        line = process.stdout.readline().strip()
        return process, port, line

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=3)

    def connect(self, port):
        connection = socket.create_connection(("127.0.0.1", port), timeout=3)
        connection.settimeout(3)
        self.addCleanup(connection.close)
        return connection

    def exchange(self, port, payload):
        connection = self.connect(port)
        connection.sendall(payload)
        result = b""
        while True:
            chunk = connection.recv(4096)
            if not chunk:
                break
            result += chunk
        return result

    def test_ping_and_status(self):
        process, port, line = self.start()
        self.assertEqual(line, "ready")
        self.assertEqual(self.exchange(port, f"{TOKEN}\tping\n".encode()),
                         b'{"ok":true,"protocol":1,"reply":"pong"}\n')
        self.assertEqual(self.exchange(port, f"{TOKEN}\tstatus\n".encode()),
                         b'{"ok":true,"protocol":1,"loaded":false}\n')
        self.assertIsNone(process.poll())

    def test_rejected_requests_do_not_change_status(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        status = self.exchange(port, f"{TOKEN}\tstatus\n".encode())
        for payload, error in [(b"wrong\tstatus\n", "unauthorized"),
                               (f"{TOKEN}\tsave\n".encode(), "unknown_command"),
                               (f"{TOKEN}\tstatus\textra\n".encode(), "malformed"),
                               (f"{TOKEN}\tping\nextra".encode(), "malformed"),
                               (b"x" * 257, "too_large")]:
            with self.subTest(error=error):
                self.assertEqual(self.exchange(port, payload),
                                 f'{{"ok":false,"error":"{error}"}}\n'.encode())
                self.assertEqual(self.exchange(port, f"{TOKEN}\tstatus\n".encode()), status)

    def test_fragmented_request_and_disconnect(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        connection = self.connect(port)
        connection.sendall(TOKEN[:20].encode())
        connection.sendall(f"{TOKEN[20:]}\tping\n".encode())
        self.assertEqual(json.loads(connection.makefile("rb").readline())["reply"], "pong")
        connection.close()
        disconnected = self.connect(port)
        disconnected.close()
        self.assertIn(b'pong', self.exchange(port, f"{TOKEN}\tping\n".encode()))

    def test_slow_connection_expires(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        slow = self.connect(port)
        slow.sendall(b"a")
        self.assertEqual(slow.recv(1), b"")
        self.assertIn(b'pong', self.exchange(port, f"{TOKEN}\tping\n".encode()))

    def test_disabled_and_invalid_configuration(self):
        for port, token, expected in [(False, None, "disabled"),
                                      (False, TOKEN, "unavailable"),
                                      (12345, None, "unavailable"),
                                      ("12garbage", TOKEN, "unavailable"),
                                      (1023, TOKEN, "unavailable"),
                                      (65536, TOKEN, "unavailable"),
                                      (12345, "short", "unavailable"),
                                      (12345, "g" * 64, "unavailable"),
                                      (12345, "a" * 129, "unavailable")]:
            with self.subTest(port=port, token=token):
                process, _, line = self.start(port, token)
                self.assertEqual(line, expected)
                stdout, stderr = process.communicate(timeout=3)
                self.assertEqual((stdout, stderr), ("", ""))
                self.assertEqual(process.returncode, 0 if expected == "disabled" else 2)

    def test_public_probe(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        env = dict(os.environ, DNFT_BRIDGE_TOKEN=TOKEN, DNFT_BRIDGE_PORT=str(port))
        probe = [sys.executable, str(ROOT / "tools/agent_bridge_probe.py")]
        for command, expected in [
                ("ping", '{"ok":true,"protocol":1,"reply":"pong"}\n'),
                ("status", '{"ok":true,"protocol":1,"loaded":false}\n')]:
            result = subprocess.run(probe + [command], env=env, capture_output=True,
                                    text=True, timeout=4)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, expected, ""))
        env["DNFT_BRIDGE_TOKEN"] = "b" * 64
        result = subprocess.run(probe, env=env, capture_output=True, text=True, timeout=4)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (1, '{"ok":false,"error":"unauthorized"}\n', ""))
        env.pop("DNFT_BRIDGE_TOKEN")
        result = subprocess.run(probe, env=env, capture_output=True, text=True, timeout=4)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("DNFT_BRIDGE_TOKEN must contain", result.stderr)
        help_result = subprocess.run(probe + ["--help"], capture_output=True, text=True, timeout=4)
        self.assertEqual((help_result.returncode, help_result.stderr), (0, ""))
        self.assertIn("DNFT_BRIDGE_PORT", help_result.stdout)

    def test_request_size_boundary(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        payload = TOKEN.encode() + b"\t" + b"x" * (256 - len(TOKEN) - 2) + b"\n"
        self.assertEqual(len(payload), 256)
        self.assertEqual(self.exchange(port, payload), b'{"ok":false,"error":"unknown_command"}\n')
        self.assertEqual(self.exchange(port, payload[:-1] + b"x\n"),
                         b'{"ok":false,"error":"too_large"}\n')

    def test_shutdown_with_pending_request(self):
        process, port, line = self.start()
        self.assertEqual(line, "ready")
        pending = self.connect(port)
        pending.sendall(b"partial")
        process.terminate()
        stdout, stderr = process.communicate(timeout=3)
        self.assertEqual((process.returncode, stdout, stderr), (0, "", ""))

    def test_token_edges_and_exact_binding(self):
        for token in ("a" * 32, "f" * 128):
            with self.subTest(length=len(token)):
                process, port, line = self.start(token=token)
                self.assertEqual(line, "ready")
                self.assertEqual(self.exchange(port, f"{token}\tping\n".encode()),
                                 b'{"ok":true,"protocol":1,"reply":"pong"}\n')
                with self.assertRaises(ConnectionRefusedError):
                    socket.create_connection(("127.0.0.2", port), timeout=1)
                self.stop(process)

    def test_auth_and_framing_adversarial(self):
        _, port, line = self.start()
        self.assertEqual(line, "ready")
        for token in (TOKEN[:-1], TOKEN + "a", TOKEN[:-1] + "b",
                      TOKEN.upper(), "\0" + TOKEN):
            with self.subTest(token=repr(token)):
                self.assertEqual(self.exchange(port, f"{token}\tstatus\n".encode()),
                                 b'{"ok":false,"error":"unauthorized"}\n')
        cases = (
            (b"\n", "malformed"),
            (f"{TOKEN}\t\n".encode(), "unknown_command"),
            (f"{TOKEN}\tping\r\n".encode(), "unknown_command"),
            (f"{TOKEN}\tping\n{TOKEN}\tstatus\n".encode(), "malformed"),
        )
        for request, code in cases:
            with self.subTest(request=request):
                self.assertEqual(self.exchange(port, request),
                                 f'{{"ok":false,"error":"{code}"}}\n'.encode())
        self.assertEqual(self.exchange(port, f"{TOKEN}\tstatus\n".encode()),
                         b'{"ok":true,"protocol":1,"loaded":false}\n')

    def test_occupied_port_fails_closed(self):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            process, _, line = self.start(occupied.getsockname()[1])
            self.assertEqual(line, "unavailable")
            stdout, stderr = process.communicate(timeout=3)
            self.assertEqual((process.returncode, stdout, stderr), (2, "", ""))


if __name__ == "__main__":
    unittest.main()
