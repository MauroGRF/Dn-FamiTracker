// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"

namespace LocalAgentFramePattern {
struct Request {
	unsigned int track = 0, frame = 0, channel = 0, expected = 0, pattern = 0;
	std::string identity;
	bool allowWrite = false;
};
inline const char *Parse(const std::string &text, Request &r)
{
	std::array<std::string, 7> fields;
	size_t begin = 0;
	for (size_t i = 0; i < fields.size(); ++i) {
		auto end = text.find(' ', begin);
		if ((i + 1 == fields.size()) != (end == std::string::npos)) return "malformed";
		fields[i] = text.substr(begin, end == std::string::npos ? end : end - begin);
		if (fields[i].empty()) return "malformed";
		begin = end + 1;
	}
	if (fields[0] != "set_frame_pattern") return "unknown_command";
	if (!LocalAgentEdit::Decimal(fields[1], r.track) || !LocalAgentEdit::Decimal(fields[2], r.frame) ||
		!LocalAgentEdit::Decimal(fields[3], r.channel) || !LocalAgentEdit::Decimal(fields[5], r.expected) ||
		!LocalAgentEdit::Decimal(fields[6], r.pattern) || fields[4].size() != 32) return "malformed";
	for (char c : fields[4]) if (LocalAgentEdit::Hex(c) < 0) return "malformed";
	r.identity = fields[4];
	return nullptr;
}
// Caller holds the UI/document lock. Only the scalar frame reference is read;
// neither source nor target note storage is allocated, copied or traversed.
template<class Doc> const char *Prepare(const Request &r, const Doc &doc, unsigned int &before)
{
	if (!r.allowWrite) return "write_disabled";
	const auto life = doc.AgentLifetime();
	if (!life || life->identity.size() != 32) return "identity_failed";
	for (char c : life->identity) if (LocalAgentEdit::Hex(c) < 0) return "identity_failed";
	const auto tracks = doc.GetTrackCount();
	const auto channels = doc.GetChannelCount();
	if (!tracks || tracks > MAX_TRACKS || channels <= 0 || channels > MAX_CHANNELS) return "snapshot_failed";
	if (r.track >= tracks || r.channel >= static_cast<unsigned int>(channels) ||
		r.pattern >= MAX_PATTERN || r.expected >= MAX_PATTERN) return "out_of_range";
	const auto frames = doc.GetFrameCount(r.track);
	if (!frames || frames > MAX_FRAMES) return "snapshot_failed";
	if (r.frame >= frames) return "out_of_range";
	if (r.identity != life->identity) return "conflict";
	before = doc.GetPatternAtFrame(r.track, r.frame, r.channel);
	if (before >= MAX_PATTERN) return "snapshot_failed";
	if (before != r.expected) return "conflict";
	return nullptr;
}
inline std::string Result(const Request &r, unsigned int before)
{
	return "{\"ok\":true,\"protocol\":1,\"document_id\":\"" + r.identity +
		"\",\"track\":" + std::to_string(r.track) + ",\"frame\":" + std::to_string(r.frame) +
		",\"channel\":" + std::to_string(r.channel) + ",\"changed\":" +
		(before == r.pattern ? "false" : "true") + ",\"before\":" + std::to_string(before) +
		",\"after\":" + std::to_string(r.pattern) + "}";
}
template<class Doc> void Apply(Doc &doc, const Request &r, unsigned int pattern)
{
	doc.SetPatternAtFrame(r.track, r.frame, r.channel, pattern);
	doc.SetModifiedFlag();
}
} // namespace LocalAgentFramePattern
