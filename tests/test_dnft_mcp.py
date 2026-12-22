"""Real MCP stdio sessions against the production bridge's portable test host."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import unittest

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    ClientSession = None

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "tools/dnft_mcp.py"
TOKEN = "a1" * 32  # Public fixture credential; never a user credential.


@unittest.skipIf(ClientSession is None, "Install tools/requirements-mcp.txt to run MCP integration tests")
class MCPTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / "bridge-host")
        subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-ISource", "Source/LocalAgentBridge.cpp",
                        "tests/local_bridge_host.cpp", "-o", cls.host], cwd=ROOT, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def available_port(self):
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            return reserve.getsockname()[1]

    def start_bridge(self, port):
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(port), DNFT_BRIDGE_TOKEN=TOKEN)
        process = subprocess.Popen([self.host], env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_bridge, process)
        self.assertTrue(select.select([process.stdout], [], [], 5)[0], "Bridge startup timed out")
        self.assertEqual(process.stdout.readline(), "ready\n")
        return process

    @staticmethod
    def stop_bridge(process):
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=3)

    @contextlib.asynccontextmanager
    async def session(self, port, token=TOKEN, config=None):
        env = dict(os.environ)
        env.pop('DNFT_BRIDGE_PORT', None)
        if port is not None:
            env['DNFT_BRIDGE_PORT'] = str(port)
        env.pop("DNFT_BRIDGE_TOKEN", None)
        if token is not None:
            env["DNFT_BRIDGE_TOKEN"] = token
        params = StdioServerParameters(command=sys.executable, args=[str(ADAPTER)] + (["--config", str(config)] if config else []),
                                       env=env, cwd=self.scratch.name)
        with tempfile.TemporaryFile(mode="w+") as errors:
            async with stdio_client(params, errlog=errors) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=8) as client:
                    await client.initialize()
                    yield client
            errors.seek(0)
            self.assertEqual(errors.read(), "", "Adapter stderr must stay quiet and credential-free")

    @contextlib.asynccontextmanager
    async def reply_fixture(self, payload):
        async def respond(reader, writer):
            await reader.readline()
            writer.write(json.dumps(payload).encode() + b"\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        listener = await asyncio.start_server(respond, "127.0.0.1", 0)
        async with listener:
            yield listener.sockets[0].getsockname()[1]

    async def test_discovery_ping_and_status(self):
        port = self.available_port()
        self.start_bridge(port)
        async with self.session(port) as client:
            listing = (await client.list_tools()).model_dump(by_alias=True)
            self.assertEqual({tool["name"] for tool in listing["tools"]}, {
                "dnft_ping", "dnft_status", "dnft_track_context", "dnft_frame_order",
                "dnft_pattern_rows", "dnft_instruments", "dnft_macro", "dnft_dpcm_map",
                "dnft_vrc7_patch", "dnft_wave", "dnft_fds_modulation", "dnft_edit_context", "dnft_set_pitch", "dnft_set_cell", "dnft_frame_matrix", "dnft_set_frame_pattern", "dnft_insert_frame", "dnft_set_cells", "dnft_frame_context", "dnft_edit_frames", "dnft_media_jobs", "dnft_oscilloscope_start", "dnft_oscilloscope_status", "dnft_audio_analysis_start", "dnft_audio_analysis_status", "dnft_audio_analysis_report", "dnft_render_wav", "dnft_render_status", "dnft_open"})
            for tool in listing["tools"]:
                self.assertEqual(tool["annotations"]["readOnlyHint"], tool['name'] not in ('dnft_set_pitch', 'dnft_set_cell', 'dnft_set_frame_pattern', 'dnft_insert_frame', 'dnft_set_cells', 'dnft_edit_frames', 'dnft_oscilloscope_start', 'dnft_audio_analysis_start', 'dnft_render_wav', 'dnft_open'))
                self.assertEqual(tool["annotations"]["destructiveHint"], tool['name'] in ('dnft_set_cell', 'dnft_set_frame_pattern', 'dnft_insert_frame', 'dnft_set_cells', 'dnft_edit_frames'))
                self.assertEqual(tool["annotations"]["idempotentHint"], tool['name'] not in ('dnft_set_pitch', 'dnft_set_cell', 'dnft_set_frame_pattern', 'dnft_insert_frame', 'dnft_set_cells', 'dnft_edit_frames', 'dnft_oscilloscope_start', 'dnft_audio_analysis_start', 'dnft_render_wav', 'dnft_open'))
                self.assertFalse(tool["annotations"]["openWorldHint"])
                if tool['name'] in ('dnft_ping', 'dnft_status', 'dnft_render_status'):
                    self.assertFalse(tool["inputSchema"].get("properties"))
            for name, expected in [
                ("dnft_ping", {"ok": True, "protocol": 1, "reply": "pong"}),
                ("dnft_status", {"ok": True, "protocol": 1, "loaded": False}),
            ]:
                result = await client.call_tool(name, {})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content, expected)
                self.assertEqual(json.loads(result.content[0].text), expected)

    async def test_private_config_without_environment_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory) / 'private'
            private.mkdir(mode=0o700)
            config = private / 'bridge.json'
            port = self.available_port()
            config.write_text(json.dumps({'port': port, 'token': TOKEN}))
            config.chmod(0o600)
            before = config.read_bytes()
            self.start_bridge(port)
            for token in (None, 'stale'):
                async with self.session(None if token is None else 'invalid', token, config) as client:
                    result = await client.call_tool('dnft_ping', {})
                    self.assertEqual(result.structured_content, {'ok': True, 'protocol': 1, 'reply': 'pong'})
            self.assertEqual(config.read_bytes(), before)

    async def test_private_config_safe_errors_and_late_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'bridge.json'
            async with self.session('invalid', None, config) as client:
                self.assertEqual(len((await client.list_tools()).tools), 29)
                for contents, mode in [(None, None), ('invalid fixture', 0o600), ('{}', 0o644)]:
                    if contents is not None:
                        config.write_text(contents)
                        config.chmod(mode)
                    result = await client.call_tool('dnft_ping', {})
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, 'Error executing tool dnft_ping: Private bridge configuration unavailable or unsafe. Run PROBAR-MCP.sh; check private file ownership and permissions.')
                    self.assertEqual(config.read_text() if config.exists() else None, contents)
                port = self.available_port()
                self.start_bridge(port)
                config.write_text(json.dumps({'port': port, 'token': TOKEN}))
                config.chmod(0o600)
                result = await client.call_tool('dnft_status', {})
                self.assertEqual(result.structured_content, {'ok': True, 'protocol': 1, 'loaded': False})

    async def test_status_snapshot(self):
        port = self.available_port()
        self.start_bridge(port)
        async with self.session(port) as client:
            result = await client.call_tool("dnft_status", {})
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content, {"ok": True, "protocol": 1, "loaded": False})

    async def test_read_only_surface(self):
        port = self.available_port()
        self.start_bridge(port)
        async with self.session(port) as client:
            before = (await client.call_tool("dnft_status", {})).structured_content
            for name, arguments in [("dnft_set_note", {}), ("dnft_status", {"command": "save"})]:
                rejected = await client.call_tool(name, arguments)
                self.assertTrue(rejected.is_error)
                self.assertIsNone(rejected.structured_content)
            after = (await client.call_tool("dnft_status", {})).structured_content
            self.assertEqual((before, after), ({"ok": True, "protocol": 1, "loaded": False},) * 2)

    async def test_bad_credentials_and_missing_configuration(self):
        port = self.available_port()
        self.start_bridge(port)
        for token, message in [("b2" * 32, "Tracker bridge rejected the session credential."),
                               (None, "Set a valid DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in the MCP server environment.")]:
            async with self.session(port, token) as client:
                failed = await client.call_tool("dnft_ping", {})
                self.assertTrue(failed.is_error)
                self.assertEqual(failed.content[0].text, "Error executing tool dnft_ping: " + message)
                wire = failed.model_dump_json()
                self.assertNotIn(TOKEN, wire)
                if token:
                    self.assertNotIn(token, wire)
        async with self.session(port) as client:
            result = await client.call_tool("dnft_status", {})
            self.assertEqual(result.structured_content, {"ok": True, "protocol": 1, "loaded": False})

    async def test_unavailable_tracker_and_recovery(self):
        port = self.available_port()
        async with self.session(port) as client:
            failed = await client.call_tool("dnft_ping", {})
            self.assertTrue(failed.is_error)
            self.assertEqual(failed.content[0].text,
                             "Error executing tool dnft_ping: Tracker bridge unavailable or returned an invalid reply.")
            self.assertNotIn(TOKEN, failed.model_dump_json())
            self.start_bridge(port)
            result = await client.call_tool("dnft_ping", {})
            self.assertEqual(result.structured_content, {"ok": True, "protocol": 1, "reply": "pong"})

    async def test_loaded_status_filters_unexpected_fields(self):
        expected = {"ok": True, "protocol": 1, "loaded": True, "modified": False,
                    "selected_track": 0, "track_count": 1, "channel_count": 5,
                    "tempo": 150, "speed": 3, "pattern_length": 64, "frame_count": 256}
        payload = {**expected, "song_path": TOKEN}
        async with self.reply_fixture(payload) as port, self.session(port) as client:
            result = await client.call_tool("dnft_status", {})
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content, expected)
            self.assertNotIn(TOKEN, result.model_dump_json())

    async def test_malformed_replies_are_safe_errors(self):
        payload = {}
        async with self.reply_fixture(payload) as port, self.session(port) as client:
            for reply in ({"ok": False, "error": TOKEN},
                          {"ok": True, "protocol": True, "loaded": False},
                          {"ok": True, "protocol": 1, "loaded": True}):
                payload.clear()
                payload.update(reply)
                result = await client.call_tool("dnft_status", {})
                self.assertTrue(result.is_error)
                self.assertEqual(result.content[0].text,
                                 "Error executing tool dnft_status: Tracker bridge unavailable or returned an invalid reply.")
                self.assertNotIn(TOKEN, result.model_dump_json())

    def test_cli_help_and_invalid_arguments(self):
        help_result = subprocess.run([sys.executable, str(ADAPTER), "--help"],
                                     capture_output=True, text=True, timeout=5)
        self.assertEqual((help_result.returncode, help_result.stderr), (0, ""))
        self.assertIn("stdio", help_result.stdout)
        self.assertIn("DNFT_BRIDGE_TOKEN", help_result.stdout)
        invalid = subprocess.run([sys.executable, str(ADAPTER), "--host", "0.0.0.0"],
                                 capture_output=True, text=True, timeout=5)
        self.assertEqual((invalid.returncode, invalid.stdout), (2, ""))
        self.assertIn("unrecognized arguments", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
