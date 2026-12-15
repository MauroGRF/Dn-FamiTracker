// Portable driver for the agent WAV render core (LocalAgentRender.h) with a fake
// tracker host. Reads one command per stdin line, prints one result line each.
// Models parsing, validation, sequencing, mute save/restore and the write gate;
// it does not model CSoundGen, MFC or Win32 file APIs.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include "LocalAgentRender.h"
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace {
struct FakeHost {
	unsigned tracks = 2;
	std::vector<std::string> names {"Pulse 1", "Pulse 2", "Triangle"};
	std::vector<bool> muted = std::vector<bool>(3, false);
	std::string identity = std::string(32, 'a');
	bool loaded = true, media = true, busy = false, failPrepare = false;
	int failStart = -1, ticksPerFile = 1, remaining = 0;
	std::vector<std::string> log;

	bool Loaded() const { return loaded; }
	bool MediaAvailable() const { return media; }
	std::string Identity() const { return identity; }
	unsigned TrackCount() const { return tracks; }
	unsigned ChannelCount() const { return static_cast<unsigned>(names.size()); }
	std::string ChannelName(unsigned c) const { return names.at(c); }
	bool Busy() const { return busy; }
	bool IsMuted(unsigned c) const { return muted.at(c); }
	void SetMuted(unsigned c, bool m) { muted.at(c) = m; }
	std::string Mutes() const
	{
		std::string out;
		for (bool m : muted) out += m ? '1' : '0';
		return out;
	}
	bool PrepareOutput(const std::string &job, const std::vector<std::string> &files)
	{
		log.push_back("prepare:" + job + ":" + std::to_string(files.size()));
		return !failPrepare;
	}
	void BeginSession() { log.push_back("begin"); }
	void EndSession() { log.push_back("end"); }
	bool StartFile(const LocalAgentRender::Request &r, const std::string &file, size_t index, size_t count)
	{
		log.push_back("start:" + std::to_string(index) + "/" + std::to_string(count) + ":" + file + ":" + Mutes() +
			":t" + std::to_string(r.track) + (r.mode == LocalAgentRender::Mode::Loops ? ":loops" : ":seconds") +
			std::to_string(r.amount));
		if (failStart == static_cast<int>(index)) return false;
		remaining = ticksPerFile;
		return true;
	}
	bool Rendering() const { return remaining > 0; }
	void StopRender() { log.push_back("stop"); remaining = 1; }
};

std::string Rest(std::istringstream &in)
{
	std::string rest;
	std::getline(in, rest);
	if (!rest.empty() && rest[0] == ' ') rest.erase(0, 1);
	return rest;
}
} // namespace

int main()
{
	FakeHost host;
	LocalAgentRender::Session session;
	std::string line;
	while (std::getline(std::cin, line)) {
		std::istringstream in(line);
		std::string op;
		in >> op;
		if (op == "set") {
			std::string key;
			in >> key;
			if (key == "name") { unsigned c; in >> c; host.names.at(c) = Rest(in); }
			else if (key == "identity") in >> host.identity;
			else if (key == "mutes") {
				std::string bits; in >> bits;
				host.names.resize(bits.size(), "Channel");
				host.muted.assign(bits.size(), false);
				for (size_t i = 0; i < bits.size(); ++i) host.muted[i] = bits[i] == '1';
			}
			else {
				int value; in >> value;
				if (key == "tracks") host.tracks = static_cast<unsigned>(value);
				else if (key == "loaded") host.loaded = value != 0;
				else if (key == "media") host.media = value != 0;
				else if (key == "busy") host.busy = value != 0;
				else if (key == "fail_prepare") host.failPrepare = value != 0;
				else if (key == "fail_start") host.failStart = value;
				else if (key == "ticks") host.ticksPerFile = value;
			}
			std::cout << "ok\n";
		}
		else if (op == "cmd") {
			const std::string text = Rest(in);
			LocalAgentInspection::Request request;
			if (const char *error = LocalAgentInspection::Parse(text, request))
				std::cout << LocalAgentInspection::Error(error) << '\n';
			else if (request.kind == LocalAgentInspection::Kind::RenderWav)
				std::cout << session.Start(request.render, host) << '\n';
			else if (request.kind == LocalAgentInspection::Kind::RenderStatus)
				std::cout << session.Status() << '\n';
			else if (session.Active() && LocalAgentInspection::BlockedWhileRendering(request.kind))
				std::cout << LocalAgentInspection::Error("busy") << '\n';
			else std::cout << "dispatch\n";
		}
		else if (op == "tick") {
			if (host.remaining > 0) --host.remaining;
			session.Tick(host);
			std::cout << "ok\n";
		}
		else if (op == "abort") { session.Abort(host); std::cout << "ok\n"; }
		else if (op == "mutes") std::cout << host.Mutes() << '\n';
		else if (op == "log") {
			for (size_t i = 0; i < host.log.size(); ++i) std::cout << (i ? "|" : "") << host.log[i];
			std::cout << '\n';
			host.log.clear();
		}
		else if (op == "outname") std::cout << (LocalAgentRender::IsOutputName(Rest(in)) ? 1 : 0) << '\n';
		else if (op == "file") {
			unsigned index; in >> index;
			std::cout << LocalAgentRender::FileName(index, Rest(in)) << '\n';
		}
		else if (op == "env") {
			AgentBridge bridge;
			const auto result = bridge.StartFromEnvironment();
			std::cout << (result == AgentBridge::StartResult::Started ? "started:" : "not_started:")
				<< bridge.MediaDirectory() << '\n';
		}
		else std::cout << "unknown\n";
	}
	return 0;
}
