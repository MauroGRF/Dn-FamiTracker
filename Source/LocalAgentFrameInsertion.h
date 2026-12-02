// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"

namespace LocalAgentFrameInsertion {
struct Request {
	unsigned int track = 0, frame = 0, expectedFrames = 0, channels = 0;
	std::array<unsigned int, MAX_CHANNELS> expected {};
	std::string identity;
	bool allowWrite = false;
};
struct Plan {
	unsigned int frames = 0, channels = 0;
	std::array<unsigned int, MAX_CHANNELS> patterns {};
	bool operator==(const Plan &other) const
	{ return frames == other.frames && channels == other.channels && patterns == other.patterns; }
};
inline const char *Parse(const std::string &text, Request &r)
{
	std::array<std::string, 6> fields;
	size_t begin = 0;
	for (size_t i = 0; i < fields.size(); ++i) {
		auto end = text.find(' ', begin);
		if ((i + 1 == fields.size()) != (end == std::string::npos)) return "malformed";
		fields[i] = text.substr(begin, end == std::string::npos ? end : end - begin);
		if (fields[i].empty()) return "malformed";
		begin = end + 1;
	}
	if (fields[0] != "insert_frame") return "unknown_command";
	if (!LocalAgentEdit::Decimal(fields[1], r.track) || !LocalAgentEdit::Decimal(fields[2], r.frame) ||
		!LocalAgentEdit::Decimal(fields[4], r.expectedFrames) || fields[3].size() != 32 ||
		fields[5].empty() || fields[5].size() > MAX_CHANNELS * 2 || fields[5].size() % 2) return "malformed";
	for (char c : fields[3]) if (LocalAgentEdit::Hex(c) < 0) return "malformed";
	r.identity = fields[3];
	r.channels = static_cast<unsigned int>(fields[5].size() / 2);
	for (unsigned int c = 0; c < r.channels; ++c) {
		int hi = LocalAgentEdit::Hex(fields[5][2*c]), lo = LocalAgentEdit::Hex(fields[5][2*c+1]);
		if (hi < 0 || lo < 0) return "malformed";
		r.expected[c] = static_cast<unsigned int>(16*hi+lo);
	}
	return nullptr;
}
// Caller holds the native UI/document lock. Free-slot lookup is const and only
// examines current-length rows; hidden rows remain intact, not promised empty.
template<class Doc> const char *Prepare(const Request &r, const Doc &doc, Plan &plan)
{
	if (!r.allowWrite) return "write_disabled";
	const auto life = doc.AgentLifetime();
	if (!life || life->stale || life->identity.size() != 32) return "identity_failed";
	for (char c : life->identity) if (LocalAgentEdit::Hex(c) < 0) return "identity_failed";
	const auto tracks = doc.GetTrackCount();
	const auto channels = doc.GetChannelCount();
	const auto available = doc.GetAvailableChannels();
	if (!tracks || tracks > MAX_TRACKS || channels <= 0 || channels > MAX_CHANNELS ||
		static_cast<unsigned int>(available) < static_cast<unsigned int>(channels) ||
		static_cast<unsigned int>(available) > MAX_CHANNELS) return "snapshot_failed";
	if (r.track >= tracks || r.frame >= MAX_FRAMES || !r.expectedFrames || r.expectedFrames > MAX_FRAMES ||
		!r.channels || r.channels > MAX_CHANNELS) return "out_of_range";
	const auto frames = doc.GetFrameCount(r.track);
	const auto length = doc.GetPatternLength(r.track);
	if (!frames || frames > MAX_FRAMES || !length || length > MAX_PATTERN_LENGTH) return "snapshot_failed";
	if (r.frame >= frames) return "out_of_range";
	if (r.identity != life->identity || r.expectedFrames != frames ||
		r.channels != static_cast<unsigned int>(channels)) return "conflict";
	for (unsigned int c = 0; c < r.channels; ++c) {
		const auto value = doc.GetPatternAtFrame(r.track, r.frame, c);
		if (value >= MAX_PATTERN) return "snapshot_failed";
		if (value != r.expected[c]) return "conflict";
	}
	if (frames == MAX_FRAMES) return "frame_limit";
	plan.frames = frames;
	plan.channels = r.channels;
	for (unsigned int c = 0; c < r.channels; ++c) {
		const auto pattern = doc.GetFirstFreePattern(r.track, c);
		if (pattern == static_cast<unsigned int>(-1)) return "no_free_pattern";
		if (pattern >= MAX_PATTERN) return "snapshot_failed";
		plan.patterns[c] = pattern;
	}
	return nullptr;
}
inline std::string Result(const Request &r, const Plan &plan)
{
	std::string out = "{\"ok\":true,\"protocol\":1,\"document_id\":\"" + r.identity +
		"\",\"track\":" + std::to_string(r.track) + ",\"after_frame\":" + std::to_string(r.frame) +
		",\"frame\":" + std::to_string(r.frame+1) + ",\"changed\":true,\"frame_count_before\":" +
		std::to_string(plan.frames) + ",\"frame_count_after\":" + std::to_string(plan.frames+1) + ",\"patterns\":[";
	for (unsigned int c = 0; c < plan.channels; ++c) {
		if (c) out += ',';
		out += std::to_string(plan.patterns[c]);
	}
	return out + "]}";
}
template<class Doc> bool Readback(const Request &r, const Plan &plan, const Doc &doc)
{
	if (doc.GetFrameCount(r.track) != plan.frames+1) return false;
	for (unsigned int c = 0; c < plan.channels; ++c)
		if (doc.GetPatternAtFrame(r.track, r.frame+1, c) != plan.patterns[c]) return false;
	return true;
}
} // namespace LocalAgentFrameInsertion
