// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "FamiTrackerTypes.h"
#include <array>
#include <memory>
#include <string>
#include <type_traits>

namespace LocalAgentEdit {
struct Address {
	unsigned int track = 0, channel = 0, pattern = 0, row = 0;
};
struct Request : Address {
	bool write = false, allowWrite = false, cell = false;
	unsigned int mask = 0;
	std::array<unsigned char, 12> patch {};
	std::string identity;
	std::array<unsigned char, 12> before {};
	unsigned int note = 0, octave = 0;
};
// UI-thread only. Shared ownership keeps action destruction independent of doc/frame lifetime.
struct Lifetime {
	std::string identity;
	unsigned int actions = 0;
	bool stale = false;
	void Invalidate() noexcept { if (actions) stale = true; }
};
std::string NewIdentity() noexcept;
inline std::string Error(const char *code)
{
	return std::string("{\"ok\":false,\"error\":\"") + code + "\"}";
}
inline int Hex(char c)
{
	return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}
inline bool Decimal(const std::string &text, unsigned int &value)
{
	if (text.empty() || (text.size() > 1 && text[0] == '0')) return false;
	value = 0;
	for (char c : text) {
		if (c < '0' || c > '9' || value > (65535U - (c - '0')) / 10) return false;
		value = value * 10 + c - '0';
	}
	return true;
}
inline const char *Parse(const std::string &text, Request &r)
{
	// Fixed positional fields, no JSON, quoting, locale, normalization or dependencies.
	std::array<std::string, 9> fields;
	size_t start = 0, count = 0;
	for (;;) {
		if (count == fields.size()) return "malformed";
		auto end = text.find(' ', start);
		fields[count++] = text.substr(start, end == std::string::npos ? end : end - start);
		if (fields[count - 1].empty()) return "malformed";
		if (end == std::string::npos) break;
		start = end + 1;
	}
	r.cell = fields[0] == "set_cell";
	r.write = r.cell || fields[0] == "set_pitch";
	if (fields[0] != "edit_context" && !r.write) return "unknown_command";
	if (count != (r.write ? 9U : 5U)) return "malformed";
	if (!Decimal(fields[1], r.track) || !Decimal(fields[2], r.channel) ||
		!Decimal(fields[3], r.pattern) || !Decimal(fields[4], r.row)) return "malformed";
	if (!r.write) return nullptr;
	if (fields[5].size() != 32 || fields[6].size() != 24) return "malformed";
	for (char c : fields[5]) if (Hex(c) < 0) return "malformed";
	for (size_t i = 0; i < r.before.size(); ++i) {
		int high = Hex(fields[6][2 * i]), low = Hex(fields[6][2 * i + 1]);
		if (high < 0 || low < 0) return "malformed";
		r.before[i] = static_cast<unsigned char>(high * 16 + low);
	}
	r.identity = fields[5];
	if (!r.cell) return Decimal(fields[7], r.note) && Decimal(fields[8], r.octave) ? nullptr : "malformed";
	if (fields[7].size() != 3 || fields[8].size() != 24) return "malformed";
	r.mask = 0;
	for (char c : fields[7]) {
		if (Hex(c) < 0) return "malformed";
		r.mask = r.mask * 16 + Hex(c);
	}
	if (!r.mask || ((r.mask & 3) != 0 && (r.mask & 3) != 3)) return "malformed";
	for (size_t i = 0; i < r.patch.size(); ++i) {
		int high = Hex(fields[8][2 * i]), low = Hex(fields[8][2 * i + 1]);
		if (high < 0 || low < 0) return "malformed";
		r.patch[i] = static_cast<unsigned char>(high * 16 + low);
		if (!(r.mask & (1U << i)) && r.patch[i]) return "malformed";
	}
	return nullptr;
}
inline bool TonalChannel(int id)
{
	switch (id) {
	case CHANID_SQUARE1: case CHANID_SQUARE2: case CHANID_TRIANGLE:
	case CHANID_VRC6_PULSE1: case CHANID_VRC6_PULSE2: case CHANID_VRC6_SAWTOOTH:
	case CHANID_MMC5_SQUARE1: case CHANID_MMC5_SQUARE2:
	case CHANID_N163_CH1: case CHANID_N163_CH2: case CHANID_N163_CH3: case CHANID_N163_CH4:
	case CHANID_N163_CH5: case CHANID_N163_CH6: case CHANID_N163_CH7: case CHANID_N163_CH8:
	case CHANID_FDS: case CHANID_VRC7_CH1: case CHANID_VRC7_CH2: case CHANID_VRC7_CH3:
	case CHANID_VRC7_CH4: case CHANID_VRC7_CH5: case CHANID_VRC7_CH6:
	case CHANID_S5B_CH1: case CHANID_S5B_CH2: case CHANID_S5B_CH3: return true;
	default: return false; // noise, DPCM, MMC5 PCM voice and unknown future IDs
	}
}
template<class Note> Note Decode(const std::array<unsigned char, 12> &raw)
{
	Note n {};
	n.Note = raw[0]; n.Octave = raw[1]; n.Instrument = raw[2]; n.Vol = raw[3];
	for (int i = 0; i < 4; ++i) {
		n.EffNumber[i] = static_cast<typename std::remove_reference<decltype(n.EffNumber[i])>::type>(raw[4 + 2 * i]);
		n.EffParam[i] = raw[5 + 2 * i];
	}
	return n;
}
template<class Note> std::string Encode(const Note &n)
{
	const unsigned char raw[] = {n.Note, n.Octave, n.Instrument, n.Vol,
		static_cast<unsigned char>(n.EffNumber[0]), n.EffParam[0],
		static_cast<unsigned char>(n.EffNumber[1]), n.EffParam[1],
		static_cast<unsigned char>(n.EffNumber[2]), n.EffParam[2],
		static_cast<unsigned char>(n.EffNumber[3]), n.EffParam[3]};
	const char hex[] = "0123456789abcdef";
	std::string out;
	out.reserve(24);
	for (auto b : raw) { out += hex[b >> 4]; out += hex[b & 15]; }
	return out;
}
inline std::string Envelope(const Address &r, const std::string &identity)
{
	return "{\"ok\":true,\"protocol\":1,\"document_id\":\"" + identity +
		"\",\"track\":" + std::to_string(r.track) + ",\"channel\":" + std::to_string(r.channel) +
		",\"pattern\":" + std::to_string(r.pattern) + ",\"row\":" + std::to_string(r.row);
}
template<class Doc> bool InRange(const Address &r, const Doc &doc)
{
	return r.track < doc.GetTrackCount() && r.channel < static_cast<unsigned int>(doc.GetChannelCount()) &&
		r.channel < MAX_CHANNELS && r.pattern < MAX_PATTERN && r.row < MAX_PATTERN_LENGTH &&
		r.row < doc.GetPatternLength(r.track);
}
// Patch note 16+v with octave 0 addresses noise value v (0..15) by meaning, so a value
// meant for Noise can never become a pitched note elsewhere. It is stored as MIDI 16+v.
inline const char *ResolveNoiseValue(int channel, std::array<unsigned char, 12> &raw)
{
	const unsigned char value = raw[0];
	if (value < 16 || value > 31) return nullptr;
	if (raw[1] != 0) return "out_of_range";
	if (channel != CHANID_NOISE) return "inapplicable";
	raw[0] = static_cast<unsigned char>(value % NOTE_RANGE + 1);
	raw[1] = static_cast<unsigned char>(value / NOTE_RANGE);
	return nullptr;
}
// Numeric validation is portable. Instrument occupancy/type and effect compatibility
// require the locked native adapter, and must run before capacity/history changes.
inline const char *ValidateCell(const Request &r, int channel, const std::array<unsigned char, 12> &raw)
{
	if (r.mask & 3) {
		if (!TonalChannel(channel) && channel != CHANID_NOISE && channel != CHANID_DPCM)
			return "inapplicable";
		const auto note = raw[0], octave = raw[1];
		if (note == NONE || note == RELEASE || note == HALT) {
			if (octave != 0) return "out_of_range";
		}
		else if (note == ECHO) {
			if (octave > ECHO_BUFFER_LENGTH) return "out_of_range";
		}
		else {
			if (note < 1 || note > 12 || octave > 7) return "out_of_range";
			if (channel == CHANID_NOISE && (MIDI_NOTE(octave, note) < 16 || MIDI_NOTE(octave, note) > 31))
				return "out_of_range";
		}
	}
	if ((r.mask & 4) && raw[2] > MAX_INSTRUMENTS) return "out_of_range";
	if ((r.mask & 8) && raw[3] > MAX_VOLUME) return "out_of_range";
	for (int slot = 0; slot < MAX_EFFECT_COLUMNS; ++slot)
		if ((r.mask & (0x30U << (2 * slot))) && raw[4 + 2 * slot] >= EF_COUNT) return "out_of_range";
	return nullptr;
}
// Caller holds the UI/document lock. Read access is nonallocating. Equality is the native
// note operator, including every hidden effect; never a padding-sensitive memcmp.
template<class Note, class Doc>
const char *Prepare(const Request &r, const Doc &doc, Note &before, Note &after)
{
	if (r.write && !r.allowWrite) return "write_disabled";
	if (doc.AgentLifetime()->identity.empty()) return "identity_failed";
	if (!InRange(r, doc)) return "out_of_range";
	if (r.write && r.identity != doc.AgentLifetime()->identity) return "conflict";
	if (r.write && !r.cell && (r.note < 1 || r.note > 12 || r.octave > 7)) return "out_of_range";
	if (!doc.ReadPatternNote(r.track, r.pattern, r.channel, r.row, &before)) return "snapshot_failed";
	after = before;
	if (!r.write) return nullptr;
	if (!(before == Decode<Note>(r.before))) return "conflict";
	if (r.cell) {
		auto merged = r.before;
		for (size_t i = 0; i < merged.size(); ++i)
			if (r.mask & (1U << i)) merged[i] = r.patch[i];
		const int channel = doc.GetChannelType(r.channel);
		if (r.mask & 3)
			if (auto *error = ResolveNoiseValue(channel, merged)) return error;
		if (auto *error = ValidateCell(r, channel, merged)) return error;
		after = Decode<Note>(merged);
		return nullptr;
	}
	if (!TonalChannel(doc.GetChannelType(r.channel)) || before.Note < 1 || before.Note > 12 || before.Octave > 7)
		return "inapplicable";
	after.Note = static_cast<unsigned char>(r.note);
	after.Octave = static_cast<unsigned char>(r.octave);
	return nullptr;
}
template<class Note, class Doc> std::string Context(const Request &r, const Doc &doc, const Note &cell)
{
	std::string out = Envelope(r, doc.AgentLifetime()->identity) + ",\"write_enabled\":" +
		(r.allowWrite ? "true" : "false") + ",\"cell\":\"" + Encode(cell) + "\",\"frames\":[";
	const auto count = doc.GetFrameCount(r.track);
	if (count > MAX_FRAMES) return Error("snapshot_failed");
	bool first = true;
	for (unsigned int f = 0; f < count; ++f) {
		if (doc.GetPatternAtFrame(r.track, f, r.channel) != r.pattern) continue;
		if (!first) out += ',';
		first = false;
		out += std::to_string(f);
	}
	out += "]}";
	return out.size() < 2048 ? out : Error("snapshot_failed");
}
template<class Note> std::string Result(const Request &r, const Note &before, const Note &after)
{
	return Envelope(r, r.identity) + ",\"changed\":" + (before == after ? "false" : "true") +
		",\"before\":\"" + Encode(before) + "\",\"after\":\"" + Encode(after) + "\"}";
}
// Explicit pattern addressing shared by native Action and fixture undo/redo.
template<class Note, class Doc> void Apply(Doc &doc, const Address &r, const Note &note)
{
	doc.SetDataAtPattern(r.track, r.pattern, r.channel, r.row, &note);
}
} // namespace LocalAgentEdit
