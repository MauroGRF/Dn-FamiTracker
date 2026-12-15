"""Public launcher permission checks; only OS-temporary portable fixtures run."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "PROBAR-MCP.sh"
PYTHON = ROOT / "artifacts/mcp-venv/bin/python"
FLAG = "DNFT_BRIDGE_ALLOW_WRITE"
SUCCESS = (
    "Starting tracker with private local configuration.\n"
    'MCP dnft_ping: {"ok": true, "protocol": 1, "reply": "pong"}\n'
    'MCP dnft_status: {"ok": true, "protocol": 1, "loaded": false}\n'
    "Session ready. Private configuration reused on future launches.\n"
    "Tracker stays open when this client/shell exits; close it normally.\n"
    "CLIENT_OK\n"
)


@unittest.skipUnless(PYTHON.is_file(), "Prepare the project MCP virtualenv first")
class WriteLauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.build.name) / "bridge-host")
        subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-ISource", "Source/LocalAgentBridge.cpp", "tests/local_bridge_host.cpp",
                        "-o", cls.host], cwd=ROOT, check=True, timeout=15)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.case = tempfile.TemporaryDirectory()
        self.addCleanup(self.case.cleanup)
        self.directory = Path(self.case.name)
        self.pidfile = self.directory / "tracker.pid"
        self.addCleanup(self.stop_fixture)
        self.config = self.directory / "private/bridge.json"
        # Observe Python startup without replacing the real SDK, probe or bridge.
        # Reports contain only flag booleans, never credentials/config contents.
        (self.directory / "sitecustomize.py").write_text('''import json
import os
from pathlib import Path
import sys
name = Path(sys.argv[0]).name
if name in ('agent_bridge_probe.py', 'dnft_mcp.py'):
    report = {'present': 'DNFT_BRIDGE_ALLOW_WRITE' in os.environ,
              'enabled': os.environ.get('DNFT_BRIDGE_ALLOW_WRITE') == '1'}
    with open(Path(os.environ['WRITE_TEST_DIR']) / (name + '.jsonl'), 'a') as out:
        out.write(json.dumps(report) + '\\n')
''')
        self.wine = self.directory / "wine-fixture"
        self.wine.write_text(f'''#!{PYTHON}
import json
import os
from pathlib import Path
import sys
root = Path(os.environ['WRITE_TEST_DIR'])
(root / 'tracker.pid').write_text(str(os.getpid()))
(root / 'tracker-argv.json').write_text(json.dumps(sys.argv[1:]))
(root / 'tracker-media.json').write_text(json.dumps(os.environ.get('DNFT_AGENT_MEDIA_DIR')))
(root / 'tracker-env.json').write_text(json.dumps({{
    'present': 'DNFT_BRIDGE_ALLOW_WRITE' in os.environ,
    'enabled': os.environ.get('DNFT_BRIDGE_ALLOW_WRITE') == '1'}}))
if os.environ.get('WRITE_TEST_EXIT') == '1':
    sys.exit(7)
with open(os.devnull, 'w') as sink:
    os.dup2(sink.fileno(), 1)
os.execv(sys.argv[1], [sys.argv[1]])
''')
        self.wine.chmod(0o700)
        self.client = self.directory / "client-fixture"
        self.client.write_text(f'''#!{PYTHON}
import json
import os
from pathlib import Path
import sys
assert Path(sys.prefix) == Path({str(PYTHON.parent.parent)!r})
assert Path.cwd() == Path({str(ROOT)!r})
root = Path(os.environ['WRITE_TEST_DIR'])
(root / 'client-argv.json').write_text(json.dumps(sys.argv[1:]))
(root / 'client-media.json').write_text(json.dumps(os.environ.get('DNFT_AGENT_MEDIA_DIR')))
(root / 'client-env.json').write_text(json.dumps({{
    'present': 'DNFT_BRIDGE_ALLOW_WRITE' in os.environ,
    'enabled': os.environ.get('DNFT_BRIDGE_ALLOW_WRITE') == '1'}}))
print('CLIENT_OK')
''')
        self.client.chmod(0o700)
        self.env = dict(os.environ, DISPLAY="write-fixture:0", WRITE_TEST_DIR=str(self.directory),
                        PYTHONPATH=str(self.directory), SHELL=str(self.client),
                        DNFT_BRIDGE_PORT="invalid", DNFT_BRIDGE_TOKEN="fixture-not-reused",
                        DNFT_MEDIA_ROOT=str(self.directory / "media"))
        self.env.pop(FLAG, None)

    def stop_fixture(self):
        if self.pidfile.exists():
            try:
                os.kill(int(self.pidfile.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass

    def launch(self, *options, shell=False, env=None):
        command = [] if shell else ["--", "./client-fixture", "argument with spaces", "--literal"]
        # Relative executable paths and caller-relative private config must freeze
        # before the launcher changes cwd, including the opt-in path.
        # The detached tracker retains stderr: pipes would make communicate()
        # wait for its natural exit rather than the launcher/client exit.
        with tempfile.TemporaryFile(mode="w+") as out, tempfile.TemporaryFile(mode="w+") as err:
            result = subprocess.run([str(LAUNCHER), "--tracker", self.host, "--wine", "./wine-fixture",
                                     "--config", "private/bridge.json", "--startup-timeout", "2",
                                     *options, *command], cwd=self.directory,
                                    env=self.env if env is None else env,
                                    stdout=out, stderr=err, text=True, timeout=15)
            out.seek(0)
            err.seek(0)
            result.stdout, result.stderr = out.read(), err.read()
            return result

    def report(self, name):
        return json.loads((self.directory / name).read_text())

    def assert_session(self, result, *, enabled=False, shell=False):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, SUCCESS, ""))
        self.assertEqual(self.report("tracker-env.json"), {"present": enabled, "enabled": enabled})
        self.assertEqual(self.report("client-env.json"), {"present": False, "enabled": False})
        for name in ("agent_bridge_probe.py", "dnft_mcp.py"):
            records = (self.directory / (name + ".jsonl")).read_text().splitlines()
            self.assertTrue(records)
            self.assertTrue(all(json.loads(line) == {"present": False, "enabled": False}
                                for line in records), records)
        self.assertEqual(self.report("tracker-argv.json"), [self.host])
        self.assertEqual(self.report("client-argv.json"),
                         ["-i"] if shell else ["argument with spaces", "--literal"])
        os.kill(int(self.pidfile.read_text()), 0)  # Client exit leaves this editor alive.

    def test_default_missing_is_read_only(self):
        self.assert_session(self.launch())

    def test_default_inherited_enablement_is_stripped(self):
        self.env[FLAG] = "1"
        self.assert_session(self.launch())

    def test_default_inherited_invalid_is_stripped(self):
        self.env[FLAG] = "true"
        self.assert_session(self.launch())

    def test_explicit_flag_enables_tracker_only(self):
        self.assert_session(self.launch("--allow-write"), enabled=True)

    def test_explicit_flag_overrides_invalid_inheritance(self):
        self.env[FLAG] = "01"
        self.assert_session(self.launch("--allow-write"), enabled=True)

    def test_interactive_shell_is_clean(self):
        self.env[FLAG] = "1"
        self.assert_session(self.launch("--allow-write", shell=True), enabled=True, shell=True)

    def test_media_folder_reaches_only_the_tracker_as_a_wine_path(self):
        # Read-only session: rendering does not need write opt-in, only the folder.
        self.env["DNFT_AGENT_MEDIA_DIR"] = "Z:\\inherited\\must-not-pass"
        self.assert_session(self.launch())
        media = self.directory / "media"
        self.assertTrue(media.is_dir())
        self.assertEqual(self.report("tracker-media.json"), "Z:" + str(media.resolve()).replace("/", "\\"))
        self.assertIsNone(self.report("client-media.json"))

    def test_config_is_reused_without_permission_persistence(self):
        # Exit checks from the first session already prove its client completed.
        self.assert_session(self.launch())
        before = self.config.read_bytes()
        self.stop_fixture()
        # No second bind to a recently used TCP port: an immediate-exit Wine
        # fixture still exercises credential loading and tracker-only opt-in.
        self.env['WRITE_TEST_EXIT'] = '1'
        result = self.launch("--allow-write")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (
            1, "Starting tracker with private local configuration.\n",
            "Tracker exited before its bridge was ready (exit 7). "
            "If another instance is open, close it normally before retrying.\n"))
        self.assertEqual(self.report("tracker-env.json"), {"present": True, "enabled": True})
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(set(json.loads(before)), {"port", "token"})

    def test_headless_flag_does_not_spawn_or_create_config(self):
        env = dict(self.env)
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        result = self.launch("--allow-write", env=env)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "", "Run this launcher from a desktop terminal with DISPLAY or WAYLAND_DISPLAY.\n"))
        self.assertFalse(self.pidfile.exists())
        self.assertFalse(self.config.exists())

    def test_invalid_option_does_not_spawn_or_mutate_fixture(self):
        self.config.parent.mkdir(mode=0o700)
        self.config.write_text("private fixture sentinel")
        self.config.chmod(0o600)
        result = self.launch("--allow-write=1")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertTrue(result.stderr.startswith("usage: launch_dnft_mcp.py "), result.stderr)
        self.assertTrue(result.stderr.endswith(
            "launch_dnft_mcp.py: error: argument --allow-write: ignored explicit argument '1'\n"), result.stderr)
        self.assertFalse(self.pidfile.exists())
        self.assertEqual(self.config.read_text(), "private fixture sentinel")

    def test_help_describes_opt_in_and_shared_privilege(self):
        result = subprocess.run([str(LAUNCHER), "--help"], capture_output=True, text=True,
                                env=self.env, cwd=self.directory, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        normalized = " ".join(result.stdout.split())
        self.assertIn("--allow-write", normalized)
        self.assertIn("read-only by default", normalized)
        self.assertIn("all bridge credential holders", normalized)
        self.assertFalse(self.pidfile.exists())
        self.assertFalse(self.config.exists())


if __name__ == "__main__":
    unittest.main()
