// Exercise the production transaction, not a second implementation of it.
#include <string>
// CString is a layout-only stand-in; no MFC method or document is executed.
using CString = std::string;
#include "PatternData.h"
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <new>
#include <string>

static bool forbid_allocations = false;
static int fail_after = -1;
void *operator new(std::size_t n) {
    if (forbid_allocations || fail_after == 0) throw std::bad_alloc();
    if (fail_after > 0) --fail_after;
    if (void *p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void *operator new[](std::size_t n) { return ::operator new(n); }
void operator delete(void *p) noexcept { std::free(p); }
void operator delete[](void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }
void operator delete[](void *p, std::size_t) noexcept { std::free(p); }

using Note = stChanNote;
using Batch = CPatternData::CellBatchStorage;
struct Store {
    Note *slots[2][4] {};
    ~Store() { for (auto &channel : slots) for (auto *p : channel) delete[] p; }
};
static int remaining = 0;
static std::unique_ptr<Note[]> allocate() {
    if (remaining-- == 0) throw std::bad_alloc();
    return std::make_unique<Note[]>(256);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    const std::string mode = argv[1];
    Store s;
    s.slots[0][0] = new Note[256];
    s.slots[0][0][255].Note = 99; // Retained noncanonical hidden-row bytes.
    s.slots[0][0][255].EffNumber[3] = EF_VIBRATO;
    s.slots[0][0][255].EffParam[3] = 91;
    auto *original = s.slots[0][0];
    const auto hidden = original[255];
    std::vector<Batch::Cell> edits {{0,0,0,{0},{1}}, {0,0,1,{0},{2}}, {1,1,0,{0},{3}}};
    if (mode == "fail_each_allocation") {
        // Existing slot requires baseline+after; missing slot requires after only.
        for (int fail = 0; fail < 3; ++fail) {
            remaining = fail;
            bool failed = false;
            try { auto batch = Batch::Prepare(s.slots, edits, allocate); }
            catch (const std::bad_alloc &) { failed = true; }
            assert(failed && s.slots[0][0] == original && !s.slots[1][1]);
            assert(original[0].Note == 0 && original[255] == hidden);
        }
        // Also fail vector reserve and each default array allocation.
        for (int fail = 0; fail < 4; ++fail) {
            fail_after = fail;
            bool failed = false;
            try { auto batch = Batch::Prepare(s.slots, edits); }
            catch (const std::bad_alloc &) { failed = true; }
            fail_after = -1;
            assert(failed && s.slots[0][0] == original && !s.slots[1][1]);
            assert(original[0].Note == 0 && original[255] == hidden);
        }
    } else if (mode == "commit_undo_redo_no_allocation") {
        auto batch = Batch::Prepare(s.slots, edits);
        assert(batch.PatternCount() == 2 && batch.Matches(s.slots));
        assert(s.slots[0][0] == original && !s.slots[1][1]);
        forbid_allocations = true;
        batch.Exchange(s.slots); batch.ReleaseBaseline();
        assert(s.slots[0][0][0].Note == 1 && s.slots[0][0][1].Note == 2);
        assert(s.slots[0][0][255] == hidden && s.slots[1][1][0].Note == 3);
        batch.Exchange(s.slots);
        assert(s.slots[0][0] == original && !s.slots[1][1] && original[0].Note == 0);
        batch.Exchange(s.slots);
        assert(s.slots[0][0][0].Note == 1 && s.slots[1][1][0].Note == 3);
        forbid_allocations = false;
    } else if (mode == "revalidate_full_storage") {
        auto batch = Batch::Prepare(s.slots, edits);
        original[255].Note = 100;
        assert(!batch.Matches(s.slots));
        original[255].Note = 99;
        assert(batch.Matches(s.slots));
        s.slots[1][1] = new Note[256]; // Allocation topology matters even if bytes match.
        assert(!batch.Matches(s.slots));
    } else if (mode == "legacy_interleaving") {
        auto first = Batch::Prepare(s.slots, edits);
        first.Exchange(s.slots); first.ReleaseBaseline();
        auto *live = s.slots[0][0];
        live[5].Note = 10; // Existing legacy single-cell write.
        live[5].Note = 0;  // Its native undo before undoing the batch.
        first.Exchange(s.slots);
        assert(s.slots[0][0] == original && original[5].Note == 0);
        first.Exchange(s.slots);
        assert(s.slots[0][0] == live && live[5].Note == 0);
        std::vector<Batch::Cell> second_edits {{0,0,0,{1},{4}}};
        auto second = Batch::Prepare(s.slots, second_edits);
        second.Exchange(s.slots); second.ReleaseBaseline();
        assert(s.slots[0][0][0].Note == 4);
        second.Exchange(s.slots); first.Exchange(s.slots);
        assert(s.slots[0][0] == original);
        first.Exchange(s.slots); second.Exchange(s.slots);
        assert(s.slots[0][0][0].Note == 4);
    } else if (mode == "reject_before_allocation") {
        const auto rejects = [&](std::vector<Batch::Cell> bad) {
            remaining = 0; bool rejected = false;
            try { auto batch = Batch::Prepare(s.slots, bad, allocate); }
            catch (const std::invalid_argument &) { rejected = true; }
            assert(rejected && remaining == 0 && s.slots[0][0] == original && !s.slots[1][1]);
        };
        rejects({{0,0,0,{1},{2}}});
        rejects({{0,0,0,{0},{1}},{0,0,0,{0},{2}}});
        rejects({{2,0,0,{0},{1}}});
        rejects({{0,4,0,{0},{1}}});
        rejects({{0,0,256,{0},{1}}});
    } else if (mode == "empty_and_bound") {
        auto empty = Batch::Prepare(s.slots, {});
        assert(empty.PatternCount() == 0 && empty.Matches(s.slots));
        std::vector<Batch::Cell> maximum;
        for (unsigned ch = 0; ch < 2; ++ch)
            for (unsigned row = 0; row < 256; ++row)
                maximum.push_back({ch, 2, row, {0}, {1}});
        auto batch = Batch::Prepare(s.slots, maximum);
        assert(batch.PatternCount() == 2);
        maximum.push_back({0,3,0,{0},{1}});
        bool rejected = false;
        try { auto bad = Batch::Prepare(s.slots, maximum); }
        catch (const std::invalid_argument &) { rejected = true; }
        assert(rejected && !s.slots[0][2] && !s.slots[0][3]);
    } else { return 2; }
    std::cout << "ok\n";
}
