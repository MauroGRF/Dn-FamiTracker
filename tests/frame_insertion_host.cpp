// Production frame Action/template/core/TCP/History with a synthetic document.
// This models AddAction ordering, not native MFC integration or lock timing.
// Fixture-only controls reuse macro 63 <operation> 0; never compiled into tracker.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include "LocalAgentFrameInsertionAction.h"
#include <cstdint>
#include <stdexcept>
#include "Action.h"
class CString;
#include "PatternNote.h"
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <iostream>
#include <map>
#include <new>
#include <thread>
#include <tuple>

namespace { int allocationsUntilFailure = -1; }
void *operator new(std::size_t size)
{
    if (allocationsUntilFailure == 0) { allocationsUntilFailure = -1; throw std::bad_alloc(); }
    if (allocationsUntilFailure > 0) --allocationsUntilFailure;
    if (void *p = std::malloc(size)) return p;
    throw std::bad_alloc();
}
void operator delete(void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }
namespace {
volatile std::sig_atomic_t running = 1;
void StopHost(int) { running = 0; }
using Key = std::tuple<unsigned int, unsigned int, unsigned int, unsigned int>;
struct Document {
    std::shared_ptr<LocalAgentEdit::Lifetime> life = std::make_shared<LocalAgentEdit::Lifetime>();
    std::map<Key, stChanNote> cells;
    bool modified = false;
    unsigned int writes = 0, mode = 0, navigation = 0;
    unsigned int referenceWrites = 0, updates = 0;
    mutable unsigned int referenceReads = 0, cellReads = 0, phaseReads = 0;
    std::array<std::array<std::array<unsigned int, MAX_CHANNELS>, MAX_FRAMES>, MAX_TRACKS> references {};
    std::array<unsigned int, MAX_TRACKS> frameCounts {};
    std::vector<std::pair<unsigned int, unsigned int>> bookmarks {{0,41},{3,73},{5,95}};
    int marker = 0;
    Document() {
        life->identity = LocalAgentEdit::NewIdentity();
        frameCounts.fill(6);
        references[0][3][2] = 5; references[0][2][2] = 2;
        references[0][2][0] = references[0][3][0] = 2;
        auto raw = std::array<unsigned char, 12> {{1, 2, 3, 16, 0, 0, 11, 0, 0, 0, 0, 0}};
        cells.emplace(Key(0, 5, 2, 0), LocalAgentEdit::Decode<stChanNote>(raw));
        raw[0] = 5;
        cells.emplace(Key(0, 2, 2, 0), LocalAgentEdit::Decode<stChanNote>(raw));
    }
    auto AgentLifetime() const { return life; }
    unsigned int GetTrackCount() const { return mode == 20 ? 0 : mode == 23 ? 65 : 64; }
    int GetChannelCount() const { return mode == 22 ? 0 : mode == 25 ? MAX_CHANNELS + 1 : mode == 34 ? MAX_CHANNELS : 5; }
    unsigned int GetPatternLength(unsigned int) const { return 64; }
    int GetAvailableChannels() const { return mode == 32 ? 4 : MAX_CHANNELS; }
    unsigned int GetFrameCount(unsigned int t) const { return mode == 21 ? 0 : mode == 24 ? 257 : mode == 33 ? 256 : frameCounts[t]; }
    unsigned int GetFirstFreePattern(unsigned int t, unsigned int c) const {
        for (unsigned int p = 0; p < MAX_PATTERN; ++p) {
            bool used = false;
            for (unsigned int f = 0; f < GetFrameCount(t); ++f)
                if (references[t][f][c] == p) { used = true; break; }
            if (used) continue;
            bool empty = true;
            for (unsigned int row = 0; row < GetPatternLength(t); ++row) {
                stChanNote note;
                ReadPatternNote(t,p,c,row,&note);
                if (!(note == stChanNote {})) { empty = false; break; }
            }
            if (empty) return p;
        }
        return static_cast<unsigned int>(-1);
    }
    bool AddFrames(unsigned int t, unsigned int index, int count) {
        auto n = frameCounts[t];
        if (mode == 35 || count != 1 || n >= MAX_FRAMES || index > n) return false;
        ++frameCounts[t];
        for (auto f = n; f > index; --f)
            for (int c = 0; c < GetAvailableChannels(); ++c)
                SetPatternAtFrame(t,f,c,references[t][f-1][c]);
        for (int c = 0; c < GetAvailableChannels(); ++c) SetPatternAtFrame(t,index,c,0);
        if (t == 0) for (auto &mark : bookmarks) if (mark.first >= index) ++mark.first;
        modified = true;
        return true;
    }
    bool RemoveFrame(unsigned int t, unsigned int index) {
        auto n = frameCounts[t];
        if (n <= 1 || index >= n) return false;
        for (auto f = index; f+1 < n; ++f)
            for (int c = 0; c < GetAvailableChannels(); ++c)
                SetPatternAtFrame(t,f,c,references[t][f+1][c]);
        for (int c = 0; c < GetAvailableChannels(); ++c) SetPatternAtFrame(t,n-1,c,0);
        if (t == 0) {
            bookmarks.erase(std::remove_if(bookmarks.begin(),bookmarks.end(),
                [index](const auto &mark) { return mark.first == index; }),bookmarks.end());
            for (auto &mark : bookmarks) if (mark.first > index) --mark.first;
        }
        --frameCounts[t];
        modified = true;
        return true;
    }
    std::string Bookmarks() const {
        std::string out = "[";
        for (size_t i = 0; i < bookmarks.size(); ++i) {
            if (i) out += ',';
            out += "["+std::to_string(bookmarks[i].first)+","+std::to_string(bookmarks[i].second)+"]";
        }
        return out+"]";
    }
    unsigned int GetPatternAtFrame(unsigned int t, unsigned int f, unsigned int c) const {
        if ((mode == 40 && updates) || (mode == 41 && phaseReads >= 5)) return MAX_PATTERN;
        ++referenceReads; ++phaseReads;
        if (mode == 26 || (mode == 16 && phaseReads == 2) || (mode == 18 && phaseReads == 3))
            return MAX_PATTERN;
        return references[t][f][c];
    }
    void SetPatternAtFrame(unsigned int t, unsigned int f, unsigned int c, unsigned int p) {
        references[t][f][c] = p; ++referenceWrites;
    }
    void SetModifiedFlag(bool value = true) { modified = value; }
    void UpdateAllViews(void *, int) {
        ++updates;
        if (mode == 19) throw std::runtime_error("synthetic notification failure");
    }
    std::uint64_t ReferenceFingerprint() const {
        std::uint64_t hash = 1469598103934665603ULL;
        for (const auto &track : references) for (const auto &frame : track) for (auto value : frame)
            hash = (hash ^ value) * 1099511628211ULL;
        return hash;
    }
    std::uint64_t NoteFingerprint() const {
        std::uint64_t hash = 1469598103934665603ULL;
        for (const auto &entry : cells) {
            for (auto value : {std::get<0>(entry.first), std::get<1>(entry.first), std::get<2>(entry.first), std::get<3>(entry.first)})
                hash = (hash ^ value) * 1099511628211ULL;
            for (auto value : LocalAgentEdit::Encode(entry.second)) hash = (hash ^ value) * 1099511628211ULL;
        }
        return hash;
    }
    int GetChannelType(unsigned int c) const {
        return c == 1 ? CHANID_SQUARE2 : c == 2 ? CHANID_TRIANGLE : c == 3 ? CHANID_NOISE : c == 4 ? CHANID_DPCM : c == 5 ? CHANID_VRC7_CH1 :
            c == 6 ? CHANID_MMC5_VOICE : CHANID_SQUARE1;
    }
    int GetChipType(unsigned int) const { return 0; }
    unsigned int GetEffColumns(unsigned int, unsigned int) const { return 0; }
    unsigned int GetSongTempo(unsigned int) const { return 150; }
    unsigned int GetSongSpeed(unsigned int) const { return 6; }
    bool GetSongGroove(unsigned int) const { return false; }
    bool ReadPatternNote(unsigned int t, unsigned int p, unsigned int c, unsigned int r, stChanNote *n) const {
        ++cellReads;
        const auto found = cells.find(Key(t, p, c, r));
        *n = found == cells.end() ? stChanNote {} : found->second;
        return true;
    }
    void Structural() { life->Invalidate(); life = std::make_shared<LocalAgentEdit::Lifetime>(); life->identity = LocalAgentEdit::NewIdentity(); }
};

}
int main()
{
    std::signal(SIGTERM, StopHost);
    auto &bridge = LocalAgentBridge();
    const auto start = bridge.StartFromEnvironment();
    if (start != AgentBridge::StartResult::Started) {
        std::cout << (start == AgentBridge::StartResult::Disabled ? "disabled" : "unavailable") << std::endl;
        return start == AgentBridge::StartResult::Disabled ? 0 : 2;
    }
    Document doc;
    History history;
    std::weak_ptr<LocalAgentEdit::Lifetime> agentHistory;
    auto guard = [&] {
        auto life = agentHistory.lock();
        if (!life || !life->actions || !life->stale) return false;
        history.Clear(); agentHistory.reset(); return true;
    };
    std::cout << "ready" << std::endl;
    auto end = std::chrono::steady_clock::now() + std::chrono::seconds(45);
    while (running && std::chrono::steady_clock::now() < end) {
        bridge.Poll([&] {
            stChanNote n {};
            return std::string("{\"ok\":true,\"modified\":") + (doc.modified ? "true" : "false") +
                ",\"frames\":" + std::to_string(doc.GetFrameCount(0)) +
                ",\"history\":" + std::to_string(history.GetUndoLevel()) + ",\"redo\":" + std::to_string(history.GetRedoLevel()) +
                ",\"writes\":" + std::to_string(doc.writes) + ",\"marker\":" + std::to_string(doc.marker) +
                ",\"allocations\":" + std::to_string(doc.cells.size()) +
                ",\"reference_writes\":" + std::to_string(doc.referenceWrites) +
                ",\"reference_reads\":" + std::to_string(doc.referenceReads) +
                ",\"life_actions\":" + std::to_string(doc.life->actions) +
                ",\"cell_reads\":" + std::to_string(doc.cellReads) +
                ",\"updates\":" + std::to_string(doc.updates) +
                ",\"navigation\":" + std::to_string(doc.navigation) +
                ",\"bookmarks\":" + doc.Bookmarks() +
                ",\"reference_fingerprint\":\"" + std::to_string(doc.ReferenceFingerprint()) +
                "\",\"note_fingerprint\":\"" + std::to_string(doc.NoteFingerprint()) +
                "\",\"document_id\":\"" + doc.life->identity +
                "\",\"cell\":\"" + LocalAgentEdit::Encode(n) + "\"}";
        }, [&](const LocalAgentInspection::Request &r) {
            if (r.kind == LocalAgentInspection::Kind::Macro && r.slot == 63) {
                auto op = r.selector;
                if (op == 0) doc.mode = 0;
                else if (op == 1) {
                    if (!guard()) if (auto *a = history.PopUndo()) { a->Undo(nullptr); if (!history.CanUndo()) doc.modified = false; }
                }
                else if (op == 2) { if (!guard()) if (auto *a = history.PopRedo()) a->Redo(nullptr); }
                else if (op == 3) ++doc.navigation;
                else if (op <= 8) doc.Structural();
                else if (op == 30) {
                    for (unsigned int p = 0; p < MAX_PATTERN; ++p) {
                        stChanNote note {}; note.Note = 1;
                        doc.cells[Key(0,p,4,0)] = note;
                    }
                }
                else if (op == 31) {
                    stChanNote note {}; note.Note = 1;
                    doc.cells[Key(0,1,0,200)] = note;
                }
                else if (op == 36) doc.frameCounts[0] = 255;
                else if (op == 38) doc.frameCounts.fill(255);
                else if (op == 39) { stChanNote note {}; note.Note = 1; doc.cells[Key(0,1,0,0)] = note; }
                else if (op == 37)
                    for (unsigned int f = 0; f < doc.frameCounts[0]; ++f) doc.references[0][f].fill(2);
                else {
                    doc.mode = op;
                    if (op == 27) doc.life->identity.clear();
                    if (op == 28) doc.life->identity = "bad";
                }
                doc.phaseReads = 0;
                return std::string("{\"ok\":true}");
            }
            if (r.kind == LocalAgentInspection::Kind::FrameMatrix)
                return LocalAgentFrameInspection::Snapshot<stChanNote>(r.matrix, doc, GetEffectFromChar);
            if (r.kind == LocalAgentInspection::Kind::InsertFrame) {
                if (doc.mode == 9) return LocalAgentEdit::Error("busy");
                if (doc.mode == 10) return LocalAgentEdit::Error("not_loaded");
                const auto &request = r.insertion;
                LocalAgentFrameInsertion::Plan plan;
                if (auto *error = LocalAgentFrameInsertion::Prepare(request,doc,plan)) return LocalAgentEdit::Error(error);
                auto reply = LocalAgentFrameInsertion::Result(request,plan);
                using InsertAction = LocalAgentFrameInsertionAction<Document>;
                std::unique_ptr<InsertAction> action;
                try {
                    allocationsUntilFailure = doc.mode == 12 ? 0 : -1;
                    history.PrepareCapacity();
                    action = std::make_unique<InsertAction>(doc,request,plan,1);
                    allocationsUntilFailure = -1;
                } catch (const std::bad_alloc &) {
                    allocationsUntilFailure = -1;
                    return LocalAgentEdit::Error("allocation_failed");
                }
                auto *recorded = action.release();
                try {
                    guard();
                    recorded->SaveUndoState(nullptr);
                    if (!recorded->SaveState(nullptr)) { delete recorded; return LocalAgentEdit::Error("conflict"); }
                    recorded->Redo(nullptr);
                    recorded->SaveRedoState(nullptr);
                    history.Push(recorded);
                    agentHistory = doc.life;
                    if (doc.mode == 17) throw std::runtime_error("synthetic post-recording failure");
                    if (!recorded->Commit() || !recorded->Live() || !LocalAgentFrameInsertion::Readback(request,plan,doc))
                        return LocalAgentEdit::Error("outcome_unknown");
                } catch (...) { return LocalAgentEdit::Error("outcome_unknown"); }
                return reply;
            }
            if (r.kind != LocalAgentInspection::Kind::EditContext)
                return LocalAgentInspection::Snapshot<stChanNote>(r, doc);
            if (doc.mode == 9) return LocalAgentEdit::Error("busy");
            if (doc.mode == 10) return LocalAgentEdit::Error("not_loaded");
            if (doc.mode == 11) return LocalAgentEdit::Error("identity_failed");
            stChanNote before, after;
            if (auto *error = LocalAgentEdit::Prepare(r.edit, doc, before, after)) return LocalAgentEdit::Error(error);
            if (!r.edit.write) return LocalAgentEdit::Context(r.edit, doc, before);
            return LocalAgentEdit::Error("unknown_command");
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    bridge.Stop();
}
