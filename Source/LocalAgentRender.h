// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Agent WAV render: request grammar, validation and a UI-thread state machine.
// Portable and MFC-free; MainFrm supplies the native host (CSoundGen, view mutes,
// Win32 folders) and tests/render_host.cpp a fake one. Host interface:
//   bool Loaded(), MediaAvailable(), Busy(), Rendering()
//   std::string Identity(), ChannelName(unsigned)
//   unsigned TrackCount(), ChannelCount()
//   bool IsMuted(unsigned); void SetMuted(unsigned, bool)
//   bool PrepareOutput(job, files); void BeginSession(); void EndSession()
//   bool StartFile(request, file, index, count); void StopRender()
#include <string>
#include <vector>

namespace LocalAgentRender {
enum class Mode { Loops, Seconds };
enum class Phase { Idle, Rendering, Done, Failed };
constexpr unsigned MaxLoops = 16, MaxSeconds = 600, MaxChannels = 28, MaxName = 32, MaxJob = 48;
constexpr size_t MaxMediaDirectory = 1024;

struct Request {
	unsigned int track = 0, amount = 0;
	Mode mode = Mode::Loops;
	std::string identity, job;
};

inline bool Decimal(const std::string &text, unsigned int &value)
{
	if (text.empty() || (text.size() > 1 && text[0] == '0')) return false;
	value = 0;
	for (char c : text) {
		if (c < '0' || c > '9' || value > (65535U - (c - '0')) / 10) return false;
		value = value * 10 + (c - '0');
	}
	return true;
}
// Same rule as tools/dnft_media.py JOB_ID: [a-z0-9][a-z0-9-]{0,47}.
inline bool ValidJob(const std::string &job)
{
	if (job.empty() || job.size() > MaxJob || job[0] == '-') return false;
	for (char c : job)
		if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-')) return false;
	return true;
}
// render_wav TRACK loops|seconds AMOUNT DOCUMENT_ID JOB. Syntax only; ranges are
// checked against the document by Session::Start.
inline const char *Parse(const std::string &text, Request &r)
{
	std::vector<std::string> fields;
	size_t begin = 0;
	for (;;) {
		const auto end = text.find(' ', begin);
		fields.push_back(text.substr(begin, end == std::string::npos ? end : end - begin));
		if (fields.back().empty() || fields.size() > 6) return "malformed";
		if (end == std::string::npos) break;
		begin = end + 1;
	}
	if (fields[0] != "render_wav") return "unknown_command";
	if (fields.size() != 6 || !Decimal(fields[1], r.track) || !Decimal(fields[3], r.amount)) return "malformed";
	if (fields[2] == "loops") r.mode = Mode::Loops;
	else if (fields[2] == "seconds") r.mode = Mode::Seconds;
	else return "malformed";
	if (fields[4].size() != 32) return "malformed";
	for (char c : fields[4])
		if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return "malformed";
	if (!ValidJob(fields[5])) return "malformed";
	r.identity = fields[4];
	r.job = fields[5];
	return nullptr;
}

// Printable ASCII minus Windows-reserved characters; trailing dots/spaces (which
// Windows strips) are replaced too, so names stay stable and JSON-safe.
inline std::string SafeName(const std::string &name)
{
	std::string out;
	for (char c : name) {
		if (out.size() == MaxName) break;
		const auto u = static_cast<unsigned char>(c);
		const bool reserved = c == '\\' || c == '/' || c == ':' || c == '*' || c == '?' ||
			c == '"' || c == '<' || c == '>' || c == '|';
		out += u < 0x20 || u > 0x7E || reserved ? '_' : c;
	}
	for (auto i = out.size(); i > 0 && (out[i - 1] == '.' || out[i - 1] == ' '); --i)
		out[i - 1] = '_';
	return out.empty() ? "Channel" : out;
}
// File 0 is master.wav; file k is "NN - <Channel>.wav" with NN = k - 1, the
// zero-based tracker channel index (the media tools index channels that way).
inline std::string FileName(unsigned int index, const std::string &channel)
{
	if (!index) return "master.wav";
	const unsigned int c = index - 1;
	return std::string(1, static_cast<char>('0' + c / 10 % 10)) + static_cast<char>('0' + c % 10) +
		" - " + SafeName(channel) + ".wav";
}
// Files a previous render of the same job may have left: master.wav and NN - *.wav.
template<class Char> bool IsOutputName(const std::basic_string<Char> &name)
{
	const std::basic_string<Char> master {'m', 'a', 's', 't', 'e', 'r', '.', 'w', 'a', 'v'};
	const std::basic_string<Char> suffix {'.', 'w', 'a', 'v'};
	if (name == master) return true;
	if (name.size() < 10 || name.compare(name.size() - 4, 4, suffix) != 0) return false;
	return name[0] >= '0' && name[0] <= '9' && name[1] >= '0' && name[1] <= '9' &&
		name[2] == ' ' && name[3] == '-' && name[4] == ' ';
}
// DNFT_AGENT_MEDIA_DIR: absolute drive path (X:\...), no "..", no control or
// wildcard characters, bounded. Returns the normalized value or empty.
template<class Char> std::basic_string<Char> MediaDirectory(const Char *value)
{
	std::basic_string<Char> text;
	if (!value) return text;
	for (const Char *p = value; *p; ++p) {
		text += *p;
		if (text.size() > MaxMediaDirectory) return {};
	}
	const auto letter = text.size() > 2 ? static_cast<unsigned long>(text[0]) : 0;
	if (text.size() < 3 || !((letter >= 'A' && letter <= 'Z') || (letter >= 'a' && letter <= 'z')) ||
		text[1] != ':' || text[2] != '\\') return {};
	for (size_t i = 0; i < text.size(); ++i) {
		const auto c = static_cast<unsigned long>(text[i]);
		if (c < 0x20 || c == '/' || c == '*' || c == '?' || c == '"' || c == '<' || c == '>' || c == '|' ||
			(c == ':' && i != 1) || (c == '.' && i + 1 < text.size() && text[i + 1] == '.')) return {};
	}
	while (text.size() > 3 && text.back() == '\\') text.pop_back();
	return text;
}

// One render at a time, driven from the UI thread: Start (bridge request), Tick
// (50 ms bridge timer) and Abort (frame teardown). Never blocks waiting for audio.
class Session {
public:
	bool Active() const { return phase == Phase::Rendering; }

	template<class Host> std::string Start(const Request &r, Host &host)
	{
		if (Active()) return Error("busy");
		if (!host.Loaded()) return Error("not_loaded");
		if (!host.MediaAvailable()) return Error("media_unavailable");
		const unsigned int limit = r.mode == Mode::Loops ? MaxLoops : MaxSeconds;
		if (r.track >= host.TrackCount() || r.amount < 1 || r.amount > limit) return Error("out_of_range");
		const std::string identity = host.Identity();
		if (identity.size() != 32) return Error("identity_failed");
		if (identity != r.identity) return Error("conflict");
		if (host.Busy()) return Error("busy");
		const unsigned int channels = host.ChannelCount();
		if (!channels || channels > MaxChannels) return Error("snapshot_failed");
		std::vector<std::string> names;
		for (unsigned int i = 0; i <= channels; ++i)
			names.push_back(FileName(i, i ? host.ChannelName(i - 1) : std::string()));
		if (!host.PrepareOutput(r.job, names)) return Error("io_failed");
		request = r;
		files = std::move(names);
		saved.clear();
		for (unsigned int c = 0; c < channels; ++c) saved.push_back(host.IsMuted(c));
		index = 0;
		stopping = false;
		error = nullptr;
		phase = Phase::Rendering;
		host.BeginSession();
		if (!Launch(host)) {
			Finish(host, Phase::Failed, "io_failed");
			return Error("io_failed");
		}
		std::string out = "{\"ok\":true,\"protocol\":1,\"job\":\"" + request.job +
			"\",\"state\":\"rendering\",\"track\":" + std::to_string(request.track) + ",\"mode\":\"" +
			(request.mode == Mode::Loops ? "loops" : "seconds") + "\",\"amount\":" +
			std::to_string(request.amount) + ",\"file_count\":" + std::to_string(files.size()) + ",\"files\":[";
		for (size_t i = 0; i < files.size(); ++i) out += (i ? ",\"" : "\"") + files[i] + "\"";
		return out + "]}";
	}

	template<class Host> void Tick(Host &host)
	{
		if (!Active()) return;
		const bool valid = host.Loaded() && host.Identity() == request.identity;
		if (host.Rendering()) {
			if (!valid && !stopping) { stopping = true; host.StopRender(); }
			return;
		}
		if (stopping || !valid) { Finish(host, Phase::Failed, "cancelled"); return; }
		if (++index == files.size()) { Finish(host, Phase::Done, nullptr); return; }
		if (!Launch(host)) Finish(host, Phase::Failed, "io_failed");
	}

	// Teardown path: request a stop and restore immediately (cannot wait).
	template<class Host> void Abort(Host &host)
	{
		if (!Active()) return;
		if (host.Rendering()) host.StopRender();
		Finish(host, Phase::Failed, "cancelled");
	}

	std::string Status() const
	{
		static const char *const names[] = {"idle", "rendering", "done", "failed"};
		const bool idle = phase == Phase::Idle;
		const bool current = !idle && phase != Phase::Done && index < files.size();
		return std::string("{\"ok\":true,\"protocol\":1,\"state\":\"") + names[static_cast<int>(phase)] +
			"\",\"job\":" + (idle ? "null" : "\"" + request.job + "\"") +
			",\"file_index\":" + std::to_string(idle ? 0 : index) +
			",\"file_count\":" + std::to_string(idle ? 0 : files.size()) +
			",\"current\":" + (current ? "\"" + files[index] + "\"" : std::string("null")) +
			",\"error\":" + (error ? std::string("\"") + error + "\"" : std::string("null")) + "}";
	}

private:
	static std::string Error(const char *code)
	{
		return std::string("{\"ok\":false,\"error\":\"") + code + "\"}";
	}
	// Master: every channel audible. Channel file k: only channel k - 1 audible.
	template<class Host> bool Launch(Host &host)
	{
		for (unsigned int c = 0; c < saved.size(); ++c)
			host.SetMuted(c, index != 0 && c != index - 1);
		return host.StartFile(request, files[index], index, files.size());
	}
	// Restores the exact mute state saved before the first file, on every path.
	template<class Host> void Finish(Host &host, Phase result, const char *code)
	{
		if (host.Loaded() && host.ChannelCount() == saved.size())
			for (unsigned int c = 0; c < saved.size(); ++c) host.SetMuted(c, saved[c]);
		phase = result;
		error = code;
		host.EndSession();
	}

	Phase phase = Phase::Idle;
	Request request;
	std::vector<std::string> files;
	std::vector<bool> saved;
	size_t index = 0;
	bool stopping = false;
	const char *error = nullptr;
};
} // namespace LocalAgentRender
