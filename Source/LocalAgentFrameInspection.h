// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"
#include <algorithm>
#include <array>
#include <string>

namespace LocalAgentFrameInspection {
struct Request {
    unsigned int track = 0, frame = 0, start = 0, end = 0, mask = 0;
};
inline const char *Parse(const std::string &text, Request &r)
{
    std::array<std::string, 6> fields;
    size_t begin = 0;
    for (size_t i = 0; i < fields.size(); ++i) {
        auto end = text.find(' ', begin);
        if ((i == 5) != (end == std::string::npos)) return "malformed";
        fields[i] = text.substr(begin, end == std::string::npos ? end : end - begin);
        begin = end + 1;
    }
    if (fields[0] != "frame_matrix" ||
        !LocalAgentEdit::Decimal(fields[1], r.track) || !LocalAgentEdit::Decimal(fields[2], r.frame) ||
        !LocalAgentEdit::Decimal(fields[3], r.start) || !LocalAgentEdit::Decimal(fields[4], r.end) ||
        fields[5].size() != 7) return "malformed";
    r.mask = 0;
    for (char c : fields[5]) {
        auto digit = LocalAgentEdit::Hex(c);
        if (digit < 0) return "malformed";
        r.mask = r.mask * 16 + digit;
    }
    return nullptr;
}
template<class Note, class Doc, class Resolver>
std::string Snapshot(const Request &r, const Doc &doc, Resolver resolve)
{
    using LocalAgentEdit::Error;
    const auto tracks = doc.GetTrackCount();
    const auto channels = doc.GetChannelCount();
    if (!tracks || tracks > MAX_TRACKS || channels <= 0 || channels > MAX_CHANNELS)
        return Error("snapshot_failed");
    if (r.track >= tracks) return Error("out_of_range");
    const auto frames = doc.GetFrameCount(r.track), length = doc.GetPatternLength(r.track);
    if (!frames || frames > MAX_FRAMES || !length || length > MAX_PATTERN_LENGTH)
        return Error("snapshot_failed");
    const auto &life = doc.AgentLifetime();
    if (!life || life->identity.size() != 32) return Error("identity_failed");
    for (char c : life->identity) if (LocalAgentEdit::Hex(c) < 0) return Error("identity_failed");
    const auto end = r.end == 256 ? length - 1 : r.end;
    if (r.frame >= frames || r.start >= length || end >= length || r.start > end ||
        (r.mask >> channels)) return Error("out_of_range");
    // All metadata is captured and validated before the first pattern read.
    struct Channel { unsigned int channel, id, chip, pattern, columns, chipIndex; };
    std::array<Channel, MAX_CHANNELS> selected {};
    const unsigned int chips[] = {SNDCHIP_NONE, SNDCHIP_VRC6, SNDCHIP_VRC7,
        SNDCHIP_FDS, SNDCHIP_MMC5, SNDCHIP_N163, SNDCHIP_S5B};
    unsigned int count = 0;
    for (int c = 0; c < channels; ++c) {
        if (r.mask && !(r.mask & (1U << c))) continue;
        auto id = static_cast<unsigned int>(doc.GetChannelType(c));
        auto chip = static_cast<unsigned int>(doc.GetChipType(c));
        auto pattern = static_cast<unsigned int>(doc.GetPatternAtFrame(r.track, r.frame, c));
        auto columns = static_cast<unsigned int>(doc.GetEffColumns(r.track, c));
        unsigned int chipIndex = 0;
        while (chipIndex < 7 && chips[chipIndex] != chip) ++chipIndex;
        if (id >= CHANNELS || chipIndex == 7 || pattern >= MAX_PATTERN || columns >= MAX_EFFECT_COLUMNS)
            return Error("snapshot_failed");
        selected[count++] = {static_cast<unsigned int>(c), id, chip, pattern, columns + 1, chipIndex};
    }
    if (!count) return Error("out_of_range");
    const auto rows = (std::min)(end - r.start + 1, 512U / count);
    const auto last = r.start + rows - 1;
    auto number = [](unsigned int n) { return std::to_string(n); };
    std::string out = "{\"ok\":true,\"protocol\":1,\"document_id\":\"" + life->identity +
        "\",\"track\":" + number(r.track) + ",\"frame\":" + number(r.frame) +
        ",\"track_count\":" + number(tracks) + ",\"frame_count\":" + number(frames) +
        ",\"channel_count\":" + number(channels) + ",\"pattern_length\":" + number(length) +
        ",\"requested_start\":" + number(r.start) + ",\"requested_end\":" + number(end) +
        ",\"row_start\":" + number(r.start) + ",\"row_end\":" + number(last) +
        ",\"next_row\":" + (last < end ? number(last + 1) : "null") + ",\"channels\":[";
    for (unsigned int i = 0; i < count; ++i) {
        const auto &c = selected[i];
        if (i) out += ',';
        out += "{\"channel\":" + number(c.channel) + ",\"id\":" + number(c.id) +
            ",\"chip\":" + number(c.chip) + ",\"pattern\":" + number(c.pattern) +
            ",\"effect_columns\":" + number(c.columns) + "}";
    }
    out += "],\"encoding\":\"cell12hex-row-major\",\"data\":\"";
    bool used[7][EF_COUNT] {};
    for (auto row = r.start; row <= last; ++row) {
        for (unsigned int i = 0; i < count; ++i) {
            const auto &c = selected[i];
            Note note {};
            if (!doc.ReadPatternNote(r.track, c.pattern, c.channel, row, &note)) return Error("snapshot_failed");
            out += LocalAgentEdit::Encode(note);
            for (int slot = 0; slot < MAX_EFFECT_COLUMNS; ++slot) {
                const auto id = static_cast<unsigned int>(note.EffNumber[slot]);
                if (id > EF_NONE && id < EF_COUNT) used[c.chipIndex][id] = true;
            }
        }
    }
    // Only used, chip-roundtripping letters are authoritative. Missing IDs require
    // numeric/raw fallback, including aliases, unknown IDs, NONE and PORTAOFF.
    out += "\",\"effect_legend\":[";
    bool firstChip = true;
    for (unsigned int chip = 0; chip < 7; ++chip) {
        std::string entries;
        for (unsigned int id = 1; id < EF_COUNT; ++id) {
            if (!used[chip][id]) continue;
            const auto letter = EFF_CHAR[id];
            bool valid = false;
            if (static_cast<unsigned char>(letter) == 255 ||
                static_cast<unsigned int>(resolve(letter, chips[chip], &valid)) != id || !valid) continue;
            if (!entries.empty()) entries += ',';
            entries += "{\"id\":" + number(id) + ",\"letter\":\"" + letter + "\"}";
        }
        if (entries.empty()) continue;
        if (!firstChip) out += ',';
        firstChip = false;
        out += "{\"chip\":" + number(chips[chip]) + ",\"effects\":[" + entries + "]}";
    }
    out += "]}";
    return out.size() < 32768 ? out : Error("snapshot_failed");
}
}
