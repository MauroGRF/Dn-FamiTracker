// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "FamiTrackerTypes.h"
#include <array>
#include <cstdint>
#include <string>
#include <vector>
#include <utility>

namespace FrameBatch {
using Row = std::array<unsigned char, MAX_CHANNELS>;
using Table = std::array<Row, MAX_FRAMES>;
using Empty = std::array<std::array<unsigned char, 32>, MAX_CHANNELS>;
struct Bookmark {
    std::uint32_t frame=0, row=0;
    std::array<std::int32_t,3> highlight {};
    bool persist=false;
    std::string name;
    bool operator==(const Bookmark &b) const noexcept {
        return frame==b.frame && row==b.row && highlight==b.highlight && persist==b.persist && name==b.name;
    }
};
struct State {
    unsigned frames=0;
    Table physical {};
    Empty empty {};
    std::vector<Bookmark> bookmarks;
    bool StructureEquals(const State &b) const noexcept {
        return frames==b.frames && physical==b.physical && bookmarks==b.bookmarks;
    }
};
// All allocation (including bookmark names) happens during preparation. The
// collection object itself is never exchanged; only its owned contents move.
template<class Contents> struct Storage {
    State baseline;
    Table alternate {};
    unsigned frames=0;
    Contents bookmarks;
};
} // namespace FrameBatch
