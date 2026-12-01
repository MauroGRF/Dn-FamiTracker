// Synthetic document/Action, production TCP/parser/core/native note equality/History.
// Fixture-only controls reuse macro 63 <operation> 0; never compiled into tracker.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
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
    int marker = 0;
    Document() { life->identity = LocalAgentEdit::NewIdentity(); }
    auto AgentLifetime() const { return life; }
    unsigned int GetTrackCount() const { return 64; }
    int GetChannelCount() const { return MAX_CHANNELS; }
    unsigned int GetPatternLength(unsigned int) const { return 256; }
    unsigned int GetFrameCount(unsigned int) const { return 256; }
    unsigned int GetPatternAtFrame(unsigned int, unsigned int, unsigned int) const { return 0; }
    int GetChannelType(unsigned int c) const {
        return c == 3 ? CHANID_NOISE : c == 4 ? CHANID_DPCM : c == 5 ? CHANID_VRC7_CH1 :
            c == 6 ? CHANID_MMC5_VOICE : CHANID_SQUARE1;
    }
    // Explicit model, NOT the production MFC CTrackerChannel helpers. Occupied
    // slots: 0=2A03, 1=VRC7, 2=FDS. Model only the compatibility cases under test.
    const char *ValidateCell(const LocalAgentEdit::Request &r, const stChanNote &n) const {
        if (!r.cell) return nullptr;
        if ((r.mask & 4) && n.Instrument != MAX_INSTRUMENTS) {
            if (n.Instrument > 2) return "inapplicable";
            if (r.channel == 4 ? n.Instrument != 0 : r.channel == 5 ? n.Instrument != 1 : n.Instrument == 1)
                return "inapplicable";
        }
        for (int slot = 0; slot < MAX_EFFECT_COLUMNS; ++slot) {
            if (!(r.mask & (0x30U << (2 * slot)))) continue;
            bool compatible = false;
            switch (n.EffNumber[slot]) {
            case EF_NONE: case EF_SPEED: case EF_JUMP: case EF_SKIP: case EF_HALT: case EF_DELAY:
                compatible = true; break;
            case EF_GROOVE: compatible = n.EffParam[slot] < MAX_GROOVE; break;
            case EF_PORTAMENTO: compatible = r.channel != 4; break;
            case EF_DPCM_PITCH: compatible = r.channel == 4 && n.EffParam[slot] <= 15; break;
            default: break;
            }
            if (!compatible) return "inapplicable";
        }
        return nullptr;
    }
    int GetChipType(unsigned int) const { return 0; }
    unsigned int GetEffColumns(unsigned int, unsigned int) const { return 0; }
    unsigned int GetSongTempo(unsigned int) const { return 150; }
    unsigned int GetSongSpeed(unsigned int) const { return 6; }
    bool GetSongGroove(unsigned int) const { return false; }
    bool ReadPatternNote(unsigned int t, unsigned int p, unsigned int c, unsigned int r, stChanNote *n) const {
        const auto found = cells.find(Key(t, p, c, r));
        if (found != cells.end()) { *n = found->second; return true; }
        if (p == 254) { *n = stChanNote {}; return true; }
        const std::array<unsigned char, 12> raw {{1, 3, 255, 254, 0, 255, 1, 254, 2, 253, 255, 252}};
        *n = LocalAgentEdit::Decode<stChanNote>(raw);
        if (p == 1) { n->Note = static_cast<unsigned char>(r == 4 ? 1 : r == 0 ? 0 : 12 + r); if (r == 4) n->Octave = 8; }
        return true;
    }
    void SetDataAtPattern(unsigned int t, unsigned int p, unsigned int c, unsigned int r, const stChanNote *n) {
        cells[Key(t, p, c, r)] = *n; modified = true; ++writes;
    }
    void Structural() { life->Invalidate(); life->identity = LocalAgentEdit::NewIdentity(); }
};
class HistoryMarker : public Action {
    int &marker;
    int id;
public:
    HistoryMarker(int &value, int number) : marker(value), id(number) {}
    bool SaveState(const CMainFrame *) override { return true; }
    void Undo(CMainFrame *) const override { marker = -id; }
    void Redo(CMainFrame *) const override { marker = id; }
    void SaveUndoState(const CMainFrame *) override {}
    void SaveRedoState(const CMainFrame *) override {}
    void RestoreUndoState(CMainFrame *) const override {}
    void RestoreRedoState(CMainFrame *) const override {}
};
class PitchAction : public Action {
    Document &doc;
    LocalAgentEdit::Address address;
    stChanNote before, after;
    std::shared_ptr<LocalAgentEdit::Lifetime> life;
public:
    PitchAction(Document &d, const LocalAgentEdit::Request &r, stChanNote b, stChanNote a) :
        doc(d), address(r), before(b), after(a), life(d.life) { ++life->actions; }
    ~PitchAction() override { --life->actions; }
    bool SaveState(const CMainFrame *) override { return true; }
    void Undo(CMainFrame *) const override { LocalAgentEdit::Apply(doc, address, before); }
    void Redo(CMainFrame *) const override { LocalAgentEdit::Apply(doc, address, after); }
    void SaveUndoState(const CMainFrame *) override {}
    void SaveRedoState(const CMainFrame *) override {}
    void RestoreUndoState(CMainFrame *) const override {}
    void RestoreRedoState(CMainFrame *) const override {}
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
    auto guard = [&] {
        if (!doc.life->actions || !doc.life->stale) return false;
        history.Clear(); doc.life->stale = false; return true;
    };
    std::cout << "ready" << std::endl;
    auto end = std::chrono::steady_clock::now() + std::chrono::seconds(25);
    while (running && std::chrono::steady_clock::now() < end) {
        bridge.Poll([&] {
            stChanNote n; doc.ReadPatternNote(0, 0, 0, 0, &n);
            return std::string("{\"ok\":true,\"modified\":") + (doc.modified ? "true" : "false") +
                ",\"history\":" + std::to_string(history.GetUndoLevel()) + ",\"redo\":" + std::to_string(history.GetRedoLevel()) +
                ",\"writes\":" + std::to_string(doc.writes) + ",\"marker\":" + std::to_string(doc.marker) +
                ",\"allocations\":1,\"cell\":\"" + LocalAgentEdit::Encode(n) + "\"}";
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
                else if (op <= 12 || op == 15) doc.mode = op;
                else if (op == 14) {
                    history.Push(new HistoryMarker(doc.marker, 1));
                    history.Push(new HistoryMarker(doc.marker, 2));
                    history.PopUndo();
                }
                else if (op == 16) {
                    history.PrepareCapacity();
                    auto marker = std::make_unique<HistoryMarker>(doc.marker, 3);
                    allocationsUntilFailure = 0;
                    history.Push(marker.release());
                    history.PopUndo()->Undo(nullptr);
                    history.PopRedo()->Redo(nullptr);
                    allocationsUntilFailure = -1;
                }
                return std::string("{\"ok\":true}");
            }
            if (r.kind != LocalAgentInspection::Kind::EditContext && r.kind != LocalAgentInspection::Kind::SetPitch &&
                r.kind != LocalAgentInspection::Kind::SetCell)
                return LocalAgentInspection::Snapshot<stChanNote>(r, doc);
            if (doc.mode == 9) return LocalAgentEdit::Error("busy");
            if (doc.mode == 10) return LocalAgentEdit::Error("not_loaded");
            if (doc.mode == 11) return LocalAgentEdit::Error("identity_failed");
            stChanNote before, after;
            if (auto *error = LocalAgentEdit::Prepare(r.edit, doc, before, after)) return LocalAgentEdit::Error(error);
            if (!r.edit.write) return LocalAgentEdit::Context(r.edit, doc, before);
            if (auto *error = doc.ValidateCell(r.edit, after)) return LocalAgentEdit::Error(error);
            auto reply = LocalAgentEdit::Result(r.edit, before, after);
            if (before == after) return reply;
            try {
                allocationsUntilFailure = doc.mode == 12 ? 0 : doc.mode == 15 ? 1 : -1;
                history.PrepareCapacity();
                auto action = std::make_unique<PitchAction>(doc, r.edit, before, after);
                guard();
                action->Redo(nullptr);
                history.Push(action.release());
            } catch (const std::bad_alloc &) { allocationsUntilFailure = -1; return LocalAgentEdit::Error("allocation_failed"); }
            stChanNote readback;
            doc.ReadPatternNote(r.edit.track, r.edit.pattern, r.edit.channel, r.edit.row, &readback);
            if (!(readback == after)) return LocalAgentEdit::Error("outcome_unknown");
            return reply;
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    bridge.Stop();
}
