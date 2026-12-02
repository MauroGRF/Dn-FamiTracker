// Production batch core/Action/History/storage over raw native-note arrays.
// Models AddAction ownership order, not MFC locks/channel compatibility/UI runtime.
// Public fixture controls: macro 63 OP 0 (see tests/test_native_cell_batch.py).
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include "LocalAgentCellBatchAction.h"
#include "PatternBatchStorage.h"
class CString;
#include "PatternNote.h"
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <thread>

namespace { bool denyNew = false; }
void *operator new(std::size_t n) {
    if (denyNew) throw std::bad_alloc();
    if (auto *p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void *operator new[](std::size_t n) { return ::operator new(n); }
void operator delete(void *p) noexcept { std::free(p); }
void operator delete[](void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }
void operator delete[](void *p, std::size_t) noexcept { std::free(p); }
namespace {
struct DenyAllocations {
    explicit DenyAllocations(bool enabled) { denyNew = enabled; }
    ~DenyAllocations() { denyNew = false; }
};
volatile std::sig_atomic_t running = 1;
void StopHost(int) { running = 0; }
int failArray = -1;
struct Table { stChanNote *slots[MAX_CHANNELS][MAX_PATTERN] {}; };
struct Document {
    using CellBatchStorage = PatternBatchStorage<stChanNote, MAX_PATTERN_LENGTH>;
    std::shared_ptr<LocalAgentEdit::Lifetime> life = std::make_shared<LocalAgentEdit::Lifetime>();
    std::unique_ptr<Table[]> tables {new Table[MAX_TRACKS]};
    unsigned mode = 0, updates = 0, writes = 0;
    bool modified = false, exceeded = false;
    Document() {
        life->identity = LocalAgentEdit::NewIdentity();
        tables[0].slots[0][0] = new stChanNote[MAX_PATTERN_LENGTH];
        // Hidden row sentinel: must survive full-pattern cloning and undo/redo.
        tables[0].slots[0][0][200].EffParam[3] = 173;
        tables[0].slots[0][0][4].Octave = 255; // Retained corruption is legal when untouched.
    }
    ~Document() { for (unsigned t=0;t<MAX_TRACKS;++t) for (auto &ch:tables[t].slots) for (auto *p:ch) delete[] p; }
    auto AgentLifetime() const { return life; }
    unsigned GetTrackCount() const { return MAX_TRACKS; }
    int GetChannelCount() const { return MAX_CHANNELS; }
    unsigned GetPatternLength(unsigned) const { return 256; }
    unsigned GetFrameCount(unsigned) const { return 6; }
    unsigned GetPatternAtFrame(unsigned, unsigned, unsigned) const { return 0; }
    int GetChannelType(unsigned c) const { return c == 3 ? CHANID_NOISE : c == 4 ? CHANID_DPCM : CHANID_SQUARE1; }
    int GetChipType(unsigned) const { return 0; }
    unsigned GetEffColumns(unsigned, unsigned) const { return 0; }
    unsigned GetSongTempo(unsigned) const { return 150; }
    unsigned GetSongSpeed(unsigned) const { return 6; }
    bool GetSongGroove(unsigned) const { return false; }
    bool ReadPatternNote(unsigned t,unsigned p,unsigned c,unsigned r,stChanNote *n) const {
        if (mode == 20 && updates) return false;
        auto *slot = tables[t].slots[c][p]; *n = slot ? slot[r] : stChanNote {}; return true;
    }
    static std::unique_ptr<stChanNote[]> Allocate() {
        if (failArray == 0) { failArray = -1; throw std::bad_alloc(); }
        if (failArray > 0) --failArray;
        return std::make_unique<stChanNote[]>(MAX_PATTERN_LENGTH);
    }
    CellBatchStorage PrepareCellBatchStorage(unsigned t,const std::vector<CellBatchStorage::Cell> &cells) const {
        return CellBatchStorage::Prepare(tables[t].slots,cells,Allocate);
    }
    bool MatchesCellBatchStorage(unsigned t,const CellBatchStorage &s) const { return s.Matches(tables[t].slots); }
    bool ExchangeCellBatchStorage(unsigned t,CellBatchStorage &s) noexcept {
        bool ok = s.Exchange(tables[t].slots); if (ok) ++writes; return ok;
    }
    void SetModifiedFlag() { modified = true; }
    void UpdateAllViews(void *,int) { ++updates; if (mode == 19) throw std::runtime_error("notify"); }
    unsigned Allocations() const {
        unsigned n=0; for (unsigned t=0;t<MAX_TRACKS;++t) for (const auto &ch:tables[t].slots) for (auto *p:ch) if (p) ++n;
        return n;
    }
    std::uint64_t Fingerprint() const {
        std::uint64_t h=1469598103934665603ULL;
        for (unsigned t=0;t<MAX_TRACKS;++t) for (unsigned c=0;c<MAX_CHANNELS;++c) for (unsigned p=0;p<MAX_PATTERN;++p) {
            auto *slot=tables[t].slots[c][p]; if (!slot) continue;
            for (auto key:{t,c,p}) h=(h^key)*1099511628211ULL;
            for (unsigned r=0;r<MAX_PATTERN_LENGTH;++r) for (auto b:LocalAgentEdit::Encode(slot[r])) h=(h^b)*1099511628211ULL;
        }
        return h;
    }
};
// Deliberate compatibility model only; actual ValidateAgentCell remains in MainFrm.
const char *Validate(const LocalAgentEdit::Request &r,const Document &,const stChanNote &n) {
    if ((r.mask&4) && n.Instrument != MAX_INSTRUMENTS && n.Instrument != 0) return "inapplicable";
    for (unsigned i=0;i<4;++i) if ((r.mask&(0x30U<<(2*i))) && n.EffNumber[i] != EF_NONE && n.EffNumber[i] != EF_SPEED) return "inapplicable";
    return nullptr;
}
// Legacy single-cell interleaving fixture; batch Action itself is production.
class LegacyAction final : public Action {
    Document &doc; LocalAgentEdit::Request r; stChanNote before,after; bool armed=false;
    void Apply(const stChanNote &n) const {
        auto &slot=doc.tables[r.track].slots[r.channel][r.pattern];
        if (!slot) slot=new stChanNote[MAX_PATTERN_LENGTH];
        slot[r.row]=n; ++doc.writes; doc.SetModifiedFlag(); doc.UpdateAllViews(nullptr,1);
    }
public:
    LegacyAction(Document &d,const LocalAgentEdit::Request &q,stChanNote b,stChanNote a):doc(d),r(q),before(b),after(a) {}
    bool SaveState(const CMainFrame *) override { return true; }
    void Undo(CMainFrame *) const override { Apply(before); }
    void Redo(CMainFrame *) const override { if (armed) Apply(after); }
    void Commit() { armed=true; Redo(nullptr); }
    void SaveUndoState(const CMainFrame *) override {}
    void SaveRedoState(const CMainFrame *) override {}
    void RestoreUndoState(CMainFrame *) const override {}
    void RestoreRedoState(CMainFrame *) const override {}
};
}
int main() {
    std::signal(SIGTERM,StopHost);
    auto &bridge=LocalAgentBridge(); auto start=bridge.StartFromEnvironment();
    if (start!=AgentBridge::StartResult::Started) { std::cout<<(start==AgentBridge::StartResult::Disabled?"disabled":"unavailable")<<std::endl; return start==AgentBridge::StartResult::Disabled?0:2; }
    Document doc; History history;
    std::cout<<"ready"<<std::endl;
    auto end=std::chrono::steady_clock::now()+std::chrono::seconds(45);
    while (running && std::chrono::steady_clock::now()<end) {
        bridge.Poll([&] {
            return std::string("{\"ok\":true,\"modified\":")+(doc.modified?"true":"false")+
                ",\"history\":"+std::to_string(history.GetUndoLevel())+",\"redo\":"+std::to_string(history.GetRedoLevel())+
                ",\"writes\":"+std::to_string(doc.writes)+",\"updates\":"+std::to_string(doc.updates)+
                ",\"actions\":"+std::to_string(doc.life->actions)+
                ",\"hidden_cell\":\""+LocalAgentEdit::Encode(doc.tables[0].slots[0][0][200])+"\""+
                ",\"allocations\":"+std::to_string(doc.Allocations())+",\"note_fingerprint\":\""+std::to_string(doc.Fingerprint())+
                "\",\"document_id\":\""+doc.life->identity+"\"}";
        },[&](const LocalAgentInspection::Request &r) -> std::string {
            if (r.kind==LocalAgentInspection::Kind::Macro && r.slot==63) {
                unsigned op=r.selector;
                if (op==1) { if (auto *a=history.PopUndo()) { a->Undo(nullptr); if (!history.CanUndo() && !doc.exceeded) doc.modified=false; } }
                else if (op==2) { if (auto *a=history.PopRedo()) a->Redo(nullptr); }
                else doc.mode=op;
                return "{\"ok\":true}";
            }
            if (doc.mode==9) return LocalAgentEdit::Error("busy");
            if (doc.mode==10) return LocalAgentEdit::Error("not_loaded");
            if ((r.kind==LocalAgentInspection::Kind::SetCells && (doc.mode==22 || doc.mode==23)) ||
                    (r.kind==LocalAgentInspection::Kind::EditContext && doc.mode==24)) {
                const auto size = doc.mode==22 ? LocalAgentCellBatch::ReplyCap-1 :
                    doc.mode==23 ? LocalAgentCellBatch::ReplyCap : 2048;
                std::string reply = "{\"ok\":true,\"pad\":\"\"}";
                reply.insert(reply.size()-2,size-reply.size(),'x');
                return reply;
            }
            if (r.kind==LocalAgentInspection::Kind::SetCells) {
                using Batch=LocalAgentCellBatchAction<Document,stChanNote>;
                LocalAgentCellBatch::Plan<stChanNote> plan;
                std::unique_ptr<Batch> action; std::string reply;
                try {
                    if (auto *error=LocalAgentCellBatch::Prepare(r.batch,doc,plan,[&](const auto &q,const auto &n){ return Validate(q,doc,n); })) return LocalAgentEdit::Error(error);
                    reply=LocalAgentCellBatch::Result(r.batch,plan);
                    if (!plan.changed) return reply;
                    std::vector<Document::CellBatchStorage::Cell> cells;
                    for (const auto &cell:plan.cells) if (!(cell.before==cell.after)) cells.push_back({cell.channel,cell.pattern,cell.row,cell.before,cell.after});
                    failArray=doc.mode>=30 && doc.mode<=33 ? static_cast<int>(doc.mode-30) : -1;
                    auto storage=doc.PrepareCellBatchStorage(r.batch.track,cells); failArray=-1;
                    if (doc.mode==12) throw std::bad_alloc(); // Deterministic capacity-phase failure.
                    history.PrepareCapacity();
                    action=std::make_unique<Batch>(doc,r.batch,plan,std::move(storage),Validate,1);
                } catch (const std::bad_alloc &) { failArray=-1; return LocalAgentEdit::Error("allocation_failed"); }
                catch (const std::invalid_argument &) { return LocalAgentEdit::Error("conflict"); }
                auto *recorded=action.get();
                try {
                    DenyAllocations guard(doc.mode==25);
                    recorded->SaveUndoState(nullptr);
                    if (!recorded->SaveState(nullptr)) return LocalAgentEdit::Error("conflict");
                    recorded->Redo(nullptr); recorded->SaveRedoState(nullptr);
                    if (history.GetUndoLevel()==History::MAX_LEVELS) doc.exceeded=true;
                    history.Push(action.release());
                    if (doc.mode==17) throw std::runtime_error("post-record");
                    if (!recorded->Commit()) return LocalAgentEdit::Error("outcome_unknown");
                    for (const auto &cell:plan.cells) {
                        stChanNote n;
                        if (!doc.ReadPatternNote(r.batch.track,cell.pattern,cell.channel,cell.row,&n) || !(n==cell.after)) return LocalAgentEdit::Error("outcome_unknown");
                    }
                } catch (...) { return LocalAgentEdit::Error("outcome_unknown"); }
                return reply;
            }
            if (r.kind==LocalAgentInspection::Kind::EditContext || r.kind==LocalAgentInspection::Kind::SetCell || r.kind==LocalAgentInspection::Kind::SetPitch) {
                stChanNote before,after;
                if (auto *error=LocalAgentEdit::Prepare(r.edit,doc,before,after)) return LocalAgentEdit::Error(error);
                if (!r.edit.write) return LocalAgentEdit::Context(r.edit,doc,before);
                if (auto *error=Validate(r.edit,doc,after)) return LocalAgentEdit::Error(error);
                auto reply=LocalAgentEdit::Result(r.edit,before,after);
                if (before==after) return reply;
                history.PrepareCapacity();
                auto action=std::make_unique<LegacyAction>(doc,r.edit,before,after); auto *recorded=action.get();
                if (history.GetUndoLevel()==History::MAX_LEVELS) doc.exceeded=true;
                history.Push(action.release()); recorded->Commit(); return reply;
            }
            return LocalAgentInspection::Snapshot<stChanNote>(r,doc);
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    bridge.Stop();
}
