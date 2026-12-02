// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"
#include <vector>

namespace LocalAgentCellBatch {
constexpr std::size_t MaxCells = 512;
constexpr std::size_t RequestCap = 65536; // Credential, tab and terminal LF included.
constexpr std::size_t ReplyCap = 131072; // Terminal LF included.
struct Request {
    unsigned track = 0;
    std::string identity;
    bool allowWrite = false;
    std::vector<LocalAgentEdit::Request> cells;
};
inline const char *Parse(const std::string &text, Request &request)
{
    std::vector<std::string> fields;
    std::size_t begin = 0;
    for (;;) {
        if (fields.size() == 4 + 6 * MaxCells) return "malformed";
        auto end = text.find(' ', begin);
        fields.push_back(text.substr(begin, end == std::string::npos ? end : end - begin));
        if (fields.back().empty()) return "malformed";
        if (end == std::string::npos) break;
        begin = end + 1;
    }
    if (fields.size() < 4 || fields[0] != "set_cells") return "malformed";
    Request parsed;
    unsigned count = 0;
    if (!LocalAgentEdit::Decimal(fields[1], parsed.track) ||
            !LocalAgentEdit::Decimal(fields[3], count)) return "malformed";
    if (!count || count > MaxCells) return "out_of_range";
    if (fields.size() != 4 + 6 * count) return "malformed";
    if (fields[2].size() != 32) return "malformed";
    for (char c : fields[2]) if (LocalAgentEdit::Hex(c) < 0) return "malformed";
    parsed.identity = fields[2];
    parsed.cells.reserve(count);
    for (unsigned i = 0; i < count; ++i) {
        const auto offset = 4 + 6 * i;
        std::string cell = "set_cell " + fields[1] + " " + fields[offset] + " " +
            fields[offset+1] + " " + fields[offset+2] + " " + fields[2] + " " +
            fields[offset+3] + " " + fields[offset+4] + " " + fields[offset+5];
        LocalAgentEdit::Request entry;
        if (auto *error = LocalAgentEdit::Parse(cell, entry)) return error;
        for (const auto &old : parsed.cells)
            if (entry.channel == old.channel && entry.pattern == old.pattern && entry.row == old.row)
                return "malformed";
        parsed.cells.push_back(std::move(entry));
    }
    request = std::move(parsed);
    return nullptr;
}

template<class Note> struct Cell {
    unsigned channel = 0, pattern = 0, row = 0;
    Note before {}, after {};
};
template<class Note> struct Plan {
    std::vector<Cell<Note>> cells;
    unsigned changed = 0;
};
// Validate the WHOLE request without allocating live note storage or changing
// history. Native compatibility is injected, keeping the legacy checker intact.
template<class Note, class Doc, class Validate>
const char *Prepare(const Request &request, const Doc &doc, Plan<Note> &plan, Validate validate)
{
    if (!request.allowWrite) return "write_disabled";
    if (request.cells.empty() || request.cells.size() > MaxCells) return "out_of_range";
    if (doc.AgentLifetime()->identity.empty()) return "identity_failed";
    const auto tracks = doc.GetTrackCount();
    if (!tracks || tracks > MAX_TRACKS) return "snapshot_failed";
    if (request.track >= tracks) return "out_of_range";
    if (request.identity != doc.AgentLifetime()->identity) return "conflict";
    const auto channels = doc.GetChannelCount();
    const auto length = doc.GetPatternLength(request.track);
    if (channels <= 0 || static_cast<unsigned>(channels) > MAX_CHANNELS ||
            !length || length > MAX_PATTERN_LENGTH) return "snapshot_failed";
    Plan<Note> prepared;
    prepared.cells.reserve(request.cells.size());
    for (std::size_t i = 0; i < request.cells.size(); ++i) {
        auto cell = request.cells[i];
        if (!cell.cell || !cell.write || cell.track != request.track || cell.identity != request.identity)
            return "malformed";
        for (std::size_t j = 0; j < i; ++j)
            if (cell.channel == request.cells[j].channel && cell.pattern == request.cells[j].pattern &&
                    cell.row == request.cells[j].row) return "malformed";
        cell.allowWrite = request.allowWrite;
        Note before {}, after {};
        if (auto *error = LocalAgentEdit::Prepare(cell, doc, before, after)) return error;
        if (auto *error = validate(cell, after)) return error;
        prepared.cells.push_back({cell.channel, cell.pattern, cell.row, before, after});
        if (!(before == after)) ++prepared.changed;
    }
    plan = std::move(prepared);
    return nullptr;
}
template<class Note> std::string Result(const Request &request, const Plan<Note> &plan)
{
    std::string out = "{\"ok\":true,\"protocol\":1,\"document_id\":\"" + request.identity +
        "\",\"track\":" + std::to_string(request.track) + ",\"changed\":" +
        (plan.changed ? "true" : "false") + ",\"changed_count\":" + std::to_string(plan.changed) + ",\"cells\":[";
    bool first = true;
    for (const auto &cell : plan.cells) {
        if (!first) out += ',';
        first = false;
        out += "{\"channel\":" + std::to_string(cell.channel) + ",\"pattern\":" +
            std::to_string(cell.pattern) + ",\"row\":" + std::to_string(cell.row) +
            ",\"changed\":" + (cell.before == cell.after ? "false" : "true") +
            ",\"before\":\"" + LocalAgentEdit::Encode(cell.before) + "\",\"after\":\"" +
            LocalAgentEdit::Encode(cell.after) + "\"}";
    }
    out += "]}";
    return out.size() + 1 <= ReplyCap ? out : LocalAgentEdit::Error("snapshot_failed");
}
} // namespace LocalAgentCellBatch
