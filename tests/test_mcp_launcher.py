"""Launcher CLI checks with a fake Wine executable and real bridge/MCP processes."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "PROBAR-MCP.sh"


@unittest.skipUnless((ROOT / "artifacts/mcp-venv/bin/python").is_file(), "Prepare the project MCP virtualenv first")
class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.build.name) / "bridge-host")
        subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-ISource", "Source/LocalAgentBridge.cpp", "tests/local_bridge_host.cpp",
                        "-o", cls.host], cwd=ROOT, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.case = tempfile.TemporaryDirectory()
        self.addCleanup(self.case.cleanup)
        self.directory = Path(self.case.name)
        self.pidfile = self.directory / "wine-fixture.pid"
        self.addCleanup(self.stop_fixture)
        self.wine = self.directory / "wine-fixture"
        self.wine.write_text("""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time
Path(os.environ['DNFT_TEST_PID']).write_text(str(os.getpid()))
Path(os.environ['DNFT_TEST_ARGV']).write_text(json.dumps(sys.argv[1:]))
mode = os.environ.get('DNFT_TEST_MODE', 'host')
if mode == 'exit':
    sys.exit(7)
if mode == 'idle':
    time.sleep(30)
    sys.exit(0)
with open(os.devnull, 'w') as sink:
    os.dup2(sink.fileno(), 1)
os.execv(sys.argv[1], [sys.argv[1]])
""")
        self.wine.chmod(0o700)
        self.env = dict(os.environ, DISPLAY="launcher-fixture:0", DNFT_TEST_PID=str(self.pidfile),
                        DNFT_TEST_ARGV=str(self.directory / 'wine-argv.json'),
                        DNFT_BRIDGE_PORT="not-a-port", DNFT_BRIDGE_TOKEN="inherited-value-must-not-be-reused",
                        DNFT_MEDIA_ROOT=str(self.directory / 'media'))  # Keep render media out of the repo.

    def stop_fixture(self):
        if self.pidfile.exists():
            try:
                os.kill(int(self.pidfile.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass

    def run_launcher(self, *, mode="host", display=True, command_style="absolute", default_tracker=False,
                     provision_default=True):
        env = dict(self.env, DNFT_TEST_MODE=mode)
        if not display:
            env.pop("DISPLAY", None)
            env.pop("WAYLAND_DISPLAY", None)
        agent = (
            "import os,re,sys; from pathlib import Path; "
            "assert re.fullmatch(r'[0-9a-f]{64}',os.environ['DNFT_BRIDGE_TOKEN']); "
            "assert 1024<=int(os.environ['DNFT_BRIDGE_PORT'])<=65535; "
            "assert os.environ['WINEARCH']=='win64'; "
            "assert Path.cwd()==Path(" + repr(str(ROOT)) + "); "
            "assert Path(sys.prefix)==Path(" + repr(str(ROOT / 'artifacts/mcp-venv')) + "); "
            "assert Path(os.environ['WINEPREFIX']).is_relative_to(Path.cwd()/'artifacts'); "
            "print('AGENT_ENV_OK')"
        )
        client_python = ROOT / "artifacts/mcp-venv/bin/python"
        client_script = self.directory / "client-fixture"
        client_script.write_text(f"#!{client_python}\nimport sys\n"
                                 "assert sys.argv[1:] == ['argument with spaces', '--literal']\n" + agent + "\n")
        client_script.chmod(0o700)
        wine_command = str(self.wine)
        client_command = [str(client_python), "-c", agent]
        if command_style == "relative":
            wine_command = "./wine-fixture"
            client_command = ["./client-fixture", "argument with spaces", "--literal"]
        elif command_style == "relative_path":
            env["PATH"] = "." + os.pathsep + env["PATH"]
            wine_command = "wine-fixture"
            client_command = ["client-fixture", "argument with spaces", "--literal"]
        launcher = [str(LAUNCHER)]
        if default_tracker:
            # Keep the production default unchanged; provision only an inert file
            # under a temporary project root, never the real artifact directory.
            project = self.directory / 'project'
            tracker = project / 'artifacts/musical-inspection/54d8c73e/app/Dn-FamiTracker.exe'
            if provision_default:
                tracker.parent.mkdir(parents=True, exist_ok=True)
                tracker.write_bytes(b'')
            bootstrap = (
                'import sys; from pathlib import Path; '
                f'sys.path.insert(0, {str(ROOT / "tools")!r}); '
                'import launch_dnft_mcp as launcher; '
                f'launcher.ROOT=Path({str(project)!r}); '
                'raise SystemExit(launcher.main())'
            )
            launcher = [str(client_python), '-c', bootstrap]
        with tempfile.TemporaryFile(mode="w+") as out, tempfile.TemporaryFile(mode="w+") as err:
            tracker_args = [] if default_tracker else ["--tracker", self.host]
            process = subprocess.Popen([*launcher, "--wine", wine_command, *tracker_args,
                                        "--startup-timeout", "2", "--config", str(self.directory / 'private/bridge.json'),
                                        "--", *client_command],
                                       cwd=self.directory, env=env, stdout=out, stderr=err)
            self.addCleanup(self.stop_launcher, process)
            code = process.wait(timeout=25)
            out.seek(0)
            err.seek(0)
            return code, out.read(), err.read()

    @staticmethod
    def stop_launcher(process):
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)

    def test_session_environment_and_mcp(self):
        code, stdout, stderr = self.run_launcher()
        expected = (
            "Starting tracker with private local configuration.\n"
            'MCP dnft_ping: {"ok": true, "protocol": 1, "reply": "pong"}\n'
            'MCP dnft_status: {"ok": true, "protocol": 1, "loaded": false}\n'
            "Session ready. Private configuration reused on future launches.\n"
            "Tracker stays open when this client/shell exits; close it normally.\n"
            "AGENT_ENV_OK\n"
        )
        self.assertEqual((code, stdout, stderr), (0, expected, ""))
        self.assertEqual(json.loads((self.directory / 'wine-argv.json').read_text()), [self.host])
        self.assertTrue(self.pidfile.is_file())
        os.kill(int(self.pidfile.read_text()), 0)  # The launcher did not kill the tracker.

    def test_default_tracker_selects_musical_inspection_build(self):
        code, stdout, stderr = self.run_launcher(mode="exit", default_tracker=True)
        self.assertEqual((code, stdout, stderr), (
            1, "Starting tracker with private local configuration.\n",
            "Tracker exited before its bridge was ready (exit 7). If another instance is open, close it normally before retrying.\n",
        ))
        self.assertEqual(json.loads((self.directory / 'wine-argv.json').read_text()), [
            str(self.directory / 'project/artifacts/musical-inspection/54d8c73e/app/Dn-FamiTracker.exe'),
        ])

    def test_missing_default_tracker_is_rejected_before_startup(self):
        code, stdout, stderr = self.run_launcher(mode="exit", default_tracker=True,
                                                provision_default=False)
        self.assertEqual((code, stdout, stderr), (
            2, '', 'Tracker, Wine or client/shell executable is unavailable; see --help.\n',
        ))
        self.assertFalse(self.pidfile.exists())
        self.assertFalse((self.directory / 'wine-argv.json').exists())
        self.assertFalse((self.directory / 'private/bridge.json').exists())

    def test_persistent_configuration(self):
        first = self.run_launcher(mode="exit")
        path = self.directory / 'private/bridge.json'
        self.assertTrue(path.is_file(), first)
        before = path.read_bytes()
        second = self.run_launcher(mode="exit")
        self.assertEqual((first, second), (first, first))
        self.assertEqual(path.read_bytes(), before)
        import json
        self.assertNotIn(json.loads(before)['token'], first[1] + first[2])

    def test_caller_paths_explicit_relative(self):
        code, stdout, stderr = self.run_launcher(command_style="relative")
        self.assertEqual((code, stderr), (0, ""), stdout)
        self.assertIn("AGENT_ENV_OK\n", stdout)

    def test_caller_paths_relative_path_entries(self):
        code, stdout, stderr = self.run_launcher(command_style="relative_path")
        self.assertEqual((code, stderr), (0, ""), stdout)
        self.assertIn("AGENT_ENV_OK\n", stdout)

    def test_wine_exit_does_not_start_agent(self):
        code, stdout, stderr = self.run_launcher(mode="exit")
        self.assertEqual((code, stdout), (1, "Starting tracker with private local configuration.\n"))
        self.assertEqual(stderr, "Tracker exited before its bridge was ready (exit 7). If another instance is open, close it normally before retrying.\n")
        self.assertNotIn("AGENT_ENV_OK", stdout)

    def test_timeout_does_not_kill_tracker(self):
        code, stdout, stderr = self.run_launcher(mode="idle")
        self.assertEqual((code, stdout), (1, "Starting tracker with private local configuration.\n"))
        self.assertEqual(stderr, "Tracker bridge was not ready within 2 seconds. Close this tracker normally before trying again.\n")
        os.kill(int(self.pidfile.read_text()), 0)

    def test_unsafe_config_does_not_start_tracker(self):
        private = self.directory / 'private'
        private.mkdir(mode=0o700)
        config = private / 'bridge.json'
        config.write_text('invalid fixture')
        config.chmod(0o600)
        code, stdout, stderr = self.run_launcher()
        self.assertEqual((code, stdout), (2, ''))
        self.assertEqual(stderr, 'Private bridge configuration unavailable or unsafe. Run PROBAR-MCP.sh; check private file ownership and permissions.\n')
        self.assertEqual(config.read_text(), 'invalid fixture')
        self.assertFalse(self.pidfile.exists())

    def test_desktop_required(self):
        code, stdout, stderr = self.run_launcher(display=False)
        self.assertEqual((code, stdout, stderr),
                         (2, "", "Run this launcher from a desktop terminal with DISPLAY or WAYLAND_DISPLAY.\n"))
        self.assertFalse(self.pidfile.exists())

    def test_help(self):
        result = subprocess.run([str(LAUNCHER), "--help"], capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("DNFT_BRIDGE_TOKEN", result.stdout)
        self.assertIn("--tracker", result.stdout)
        self.assertRegex(result.stdout, r"musical-\s*inspection\s+54d8c73e\s+x64\s+Release")


if __name__ == "__main__":
    unittest.main()
