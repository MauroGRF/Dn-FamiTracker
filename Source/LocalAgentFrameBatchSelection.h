// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
namespace LocalAgentFrameBatch {
inline int SafeFrame(int frame,unsigned count) noexcept {
    return frame<0 ? 0 : static_cast<unsigned>(frame)>=count ? static_cast<int>(count)-1 : frame;
}
inline bool UnsafeSelection(int start,int end,unsigned count) noexcept {
    return start<0 || end<0 || static_cast<unsigned>(start)>=count || static_cast<unsigned>(end)>=count;
}
} // namespace LocalAgentFrameBatch
