Dn-FamiTracker with agent access (unofficial)
=============================================

This is a modified version of Dn-FamiTracker, not an official release. It lets an
AI agent on your computer read the open song and, if you allow it, edit it.
Do not report its problems to the Dn-FamiTracker project.

You need 64-bit Windows 10 or 11 and one of these agents, already installed and
signed in: Claude Code, Codex, OpenCode or Antigravity CLI.

Start
-----

1. Unzip the whole folder where it will stay. If you move it later, run setup again.
2. Run setup.bat and choose which agents to connect. Restart those agents.
3. Open the tracker:
     start-tracker.bat           agents can only read the song
     start-tracker-editing.bat   agents can also edit it
4. Ask your agent something, for example: "how many frames does this song have?"

Opening app\Dn-FamiTracker.exe directly works, but agents cannot connect to it.
Windows may warn that the program is not signed.

Good to know
------------

- Save a copy of your song before letting an agent edit it. Its edits can be undone
  with Ctrl+Z, and nothing is saved until you save.
- What the agent reads from the song is sent to the company behind that agent, under
  your own account.
- Agents can open the tracker themselves, read only. To let them open a song by name,
  put it in the modules folder.
- The key that connects agents to the tracker is stored for your Windows user in
  %LOCALAPPDATA%\Dn-FamiTracker-Agent. Do not share it.
- Audio rendering, audio analysis and the agent panel inside the tracker do not work
  on Windows yet.

Remove
------

Run remove.bat, then delete this folder and %LOCALAPPDATA%\Dn-FamiTracker-Agent.
Before each change, setup copies the settings of each agent next to the original,
with "before-dn-famitracker" in the name. Those copies can contain private data;
delete them when you no longer need them.

License
-------

GPL version 3 or later; see LICENSE.md. SOURCE.txt says where to get the exact
source code of this build. Python and its packages keep their own licenses, inside
the python folder.
