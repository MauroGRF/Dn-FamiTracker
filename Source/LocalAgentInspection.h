// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "FamiTrackerTypes.h"
#include "LocalAgentEdit.h"
#include "LocalAgentCellBatch.h"
#include "LocalAgentFrameBatch.h"
#include "LocalAgentFrameInspection.h"
#include "LocalAgentFramePattern.h"
#include "LocalAgentFrameInsertion.h"
#include "LocalAgentPanel.h"
#include "LocalAgentRender.h"
#include <algorithm>
#include <string>

namespace LocalAgentInspection {
enum class Kind { Status, Context, Order, Notes, Instruments, Macro, Dpcm, Patch, Wave, Modulation, EditContext, SetPitch, SetCell, FrameMatrix, SetFramePattern, InsertFrame, SetCells, FrameContext, EditFrames, RenderWav, RenderStatus, Panel };
struct Request {
	Kind kind = Kind::Status;
	LocalAgentEdit::Request edit;
	LocalAgentCellBatch::Request batch;
	LocalAgentFrameBatch::Request frames;
	LocalAgentFrameInspection::Request matrix;
	LocalAgentFramePattern::Request framePattern;
	LocalAgentFrameInsertion::Request insertion;
	LocalAgentRender::Request render;
	LocalAgentPanel::Request panel;
	unsigned int track = 0, channel = 0, pattern = 0, start = 0;
	unsigned int slot = 0, selector = 0;
};
inline std::string Error(const char *code)
{
	return std::string("{\"ok\":false,\"error\":\"") + code + "\"}";
}
// Document writes are refused with busy while an agent WAV render runs; reads,
// status and render_status stay available.
inline bool BlockedWhileRendering(Kind kind)
{
	return kind == Kind::SetPitch || kind == Kind::SetCell || kind == Kind::SetCells ||
		kind == Kind::SetFramePattern || kind == Kind::InsertFrame || kind == Kind::EditFrames;
}
// Syntax is checked before the UI/document callback. No locale, signs or overflow.
inline const char *Parse(const std::string &text, Request &request)
{
	auto space = text.find(' ');
	auto verb = text.substr(0, space);
	if (verb == "frame_context" || verb == "edit_frames") {
		request.kind = verb == "frame_context" ? Kind::FrameContext : Kind::EditFrames;
		return LocalAgentFrameBatch::Parse(text, request.frames);
	}
	if (LocalAgentPanel::IsVerb(verb)) {
		request.kind = Kind::Panel;
		return LocalAgentPanel::Parse(text, request.panel);
	}
	if (verb == "render_wav") {
		request.kind = Kind::RenderWav;
		return LocalAgentRender::Parse(text, request.render);
	}
	if (verb == "render_status") {
		request.kind = Kind::RenderStatus;
		return space == std::string::npos ? nullptr : "malformed";
	}
	if (verb == "set_cells") {
		request.kind = Kind::SetCells;
		return LocalAgentCellBatch::Parse(text, request.batch);
	}
	if (verb == "insert_frame") {
		request.kind = Kind::InsertFrame;
		return LocalAgentFrameInsertion::Parse(text, request.insertion);
	}
	if (verb == "set_frame_pattern") {
		request.kind = Kind::SetFramePattern;
		return LocalAgentFramePattern::Parse(text, request.framePattern);
	}
	if (verb == "frame_matrix") {
		request.kind = Kind::FrameMatrix;
		return LocalAgentFrameInspection::Parse(text, request.matrix);
	}
	if (verb == "edit_context" || verb == "set_pitch" || verb == "set_cell") {
		request.kind = verb == "set_cell" ? Kind::SetCell : verb == "set_pitch" ? Kind::SetPitch : Kind::EditContext;
		return LocalAgentEdit::Parse(text, request.edit);
	}
	unsigned int count = 0;
	if (verb == "context") { request.kind = Kind::Context; count = 2; }
	else if (verb == "order") { request.kind = Kind::Order; count = 3; }
	else if (verb == "notes") { request.kind = Kind::Notes; count = 4; }
	else if (verb == "instruments") { request.kind = Kind::Instruments; count = 1; }
	else if (verb == "macro") { request.kind = Kind::Macro; count = 3; }
	else if (verb == "dpcm") { request.kind = Kind::Dpcm; count = 2; }
	else if (verb == "patch") { request.kind = Kind::Patch; count = 1; }
	else if (verb == "wave") { request.kind = Kind::Wave; count = 3; }
	else if (verb == "modulation") { request.kind = Kind::Modulation; count = 2; }
	else return "unknown_command";
	unsigned int values[4] {};
	for (unsigned int i = 0; i < count; ++i) {
		if (space == std::string::npos) return "malformed";
		auto begin = space + 1;
		space = text.find(' ', begin);
		auto end = space == std::string::npos ? text.size() : space;
		if (begin == end || (end - begin > 1 && text[begin] == '0')) return "malformed";
		for (auto p = begin; p < end; ++p) {
			if (text[p] < '0' || text[p] > '9') return "malformed";
			values[i] = values[i] * 10 + text[p] - '0';
			if (values[i] > 65535) return "malformed";
		}
	}
	if (space != std::string::npos) return "malformed";
	request.slot = values[0];
	request.selector = values[1];
	request.track = values[0];
	request.channel = values[1];
	request.start = values[count - 1];
	if (request.kind == Kind::Notes) request.pattern = values[2];
	return nullptr;
}
inline std::string Number(unsigned int value) { return std::to_string(value); }
inline std::string Page(unsigned int start, unsigned int end, unsigned int total)
{
	return ",\"start\":" + Number(start) + ",\"next\":" +
		(end < total ? Number(end) : "null");
}

// Caller owns UI-thread document lock. Doc and Note are native types in MainFrm,
// synthetic types in the portable host; parsing/validation/JSON are shared.
template<class Note, class Doc>
std::string Snapshot(const Request &r, const Doc &doc)
{
	if (r.track >= doc.GetTrackCount() || r.channel >= static_cast<unsigned int>(doc.GetChannelCount()))
		return Error("out_of_range");
	const auto length = doc.GetPatternLength(r.track);
	const auto frames = doc.GetFrameCount(r.track);
	const auto channels = static_cast<unsigned int>(doc.GetChannelCount());
	if ((r.kind == Kind::Context && r.start >= channels) ||
		(r.kind == Kind::Order && r.start >= frames) ||
		(r.kind == Kind::Notes && (r.pattern >= MAX_PATTERN || r.start >= length)))
		return Error("out_of_range");
	std::string out = "{\"ok\":true,\"protocol\":1,\"track\":" + Number(r.track);
	if (r.kind == Kind::Context) {
		auto end = (std::min)(r.start + 4, channels);
		out += ",\"track_count\":" + Number(doc.GetTrackCount()) +
			",\"channel_count\":" + Number(channels) + ",\"pattern_length\":" + Number(length) +
			",\"frame_count\":" + Number(frames) + ",\"tempo\":" + Number(doc.GetSongTempo(r.track)) +
			",\"speed\":" + Number(doc.GetSongSpeed(r.track)) +
			",\"groove\":" + (doc.GetSongGroove(r.track) ? "true" : "false") + Page(r.start, end, channels) + ",\"channels\":[";
		for (auto c = r.start; c < end; ++c) {
			if (c != r.start) out += ',';
			out += "{\"channel\":" + Number(c) + ",\"id\":" + Number(doc.GetChannelType(c)) +
				",\"chip\":" + Number(doc.GetChipType(c)) +
				",\"effect_columns\":" + Number(doc.GetEffColumns(r.track, c) + 1) + "}";
		}
	}
	else if (r.kind == Kind::Order) {
		auto end = (std::min)(r.start + 16, frames);
		out += ",\"channel\":" + Number(r.channel) + ",\"frame_count\":" + Number(frames) +
			Page(r.start, end, frames) + ",\"patterns\":[";
		for (auto f = r.start; f < end; ++f) {
			if (f != r.start) out += ',';
			out += Number(doc.GetPatternAtFrame(r.track, f, r.channel));
		}
	}
	else if (r.kind == Kind::Notes) {
		auto end = (std::min)(r.start + 4, length);
		out += ",\"channel\":" + Number(r.channel) + ",\"pattern\":" + Number(r.pattern) +
			",\"pattern_length\":" + Number(length) + Page(r.start, end, length) + ",\"rows\":[";
		for (auto row = r.start; row < end; ++row) {
			Note note {};
			if (!doc.ReadPatternNote(r.track, r.pattern, r.channel, row, &note)) return Error("snapshot_failed");
			if (row != r.start) out += ',';
			out += "{\"row\":" + Number(row) + ",\"note\":" + Number(note.Note) +
				",\"octave\":" + Number(note.Octave) + ",\"instrument\":" + Number(note.Instrument) +
				",\"volume\":" + Number(note.Vol) + ",\"effects\":[";
			for (int e = 0; e < MAX_EFFECT_COLUMNS; ++e) {
				if (e) out += ',';
				unsigned int id = note.EffNumber[e];
				std::string letter = "null";
				if (id < EF_COUNT && static_cast<unsigned char>(EFF_CHAR[id]) != 255)
					letter = std::string("\"") + EFF_CHAR[id] + "\"";
				out += "{\"id\":" + Number(id) + ",\"letter\":" + letter +
					",\"param\":" + Number(note.EffParam[e]) + "}";
			}
			out += "]}";
		}
	}
	else return Error("snapshot_failed");
	return out + "]}";
}
} // namespace LocalAgentInspection
