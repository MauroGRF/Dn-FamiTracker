// Production TCP/parser/planner/action/History/raw storage; modeled MFC document,
// UI lock, navigation and notification. No app, file save, playback or live song.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include "LocalAgentFrameBatchAction.h"
#include "LocalAgentFramePatternAction.h"
#include "LocalAgentFrameBatchSelection.h"
#include "BookmarkCollection.h"
#include "Bookmark.h"
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <thread>
// Test-only typed access to the existing const, nonallocating reader. Explicit
// instantiation may name a private member; production visibility is unchanged.
struct ConstPatternReader {
    using Type = stChanNote *(CPatternData::*)(unsigned, unsigned, unsigned) const;
    friend Type PatternReader(ConstPatternReader);
};
template<class Tag, typename Tag::Type Member> struct PrivateReader {
    friend typename Tag::Type PatternReader(Tag) { return Member; }
};
template struct PrivateReader<ConstPatternReader,
    static_cast<ConstPatternReader::Type>(&CPatternData::GetPatternData)>;
namespace { bool denyNew=false; unsigned noteArrays=0; }
void *operator new(std::size_t n) {
    if (denyNew) throw std::bad_alloc();
    if (auto *p=std::malloc(n?n:1)) return p;
    throw std::bad_alloc();
}
void *operator new[](std::size_t n) { auto *p=::operator new(n); ++noteArrays; return p; }
void operator delete(void *p) noexcept { std::free(p); }
void operator delete[](void *p) noexcept { if (p) --noteArrays; std::free(p); }
void operator delete(void *p,std::size_t) noexcept { std::free(p); }
void operator delete[](void *p,std::size_t) noexcept { if (p) --noteArrays; std::free(p); }
namespace {
struct Guard { explicit Guard(bool deny) { denyNew=deny; } ~Guard() { denyNew=false; } };
volatile std::sig_atomic_t running=1;
void Stop(int) { running=0; }
struct Document {
    using FrameBatchStorage=FrameBatch::Storage<CBookmarkCollection::Contents>;
    std::shared_ptr<LocalAgentEdit::Lifetime> life=std::make_shared<LocalAgentEdit::Lifetime>();
    std::array<std::unique_ptr<CPatternData>,2> tracks;
    std::array<CBookmarkCollection,2> marks;
    unsigned mode=0,writes=0,updates=0,selected=0;
    int cursor=2,start=0,end=2;
    bool selecting=true,modified=false,exceeded=false;
    Document() {
        life->identity="11111111111111111111111111111111";
        for (unsigned t=0;t<2;++t) {
            tracks[t]=std::make_unique<CPatternData>(64);
            tracks[t]->SetFrameCount(3);
            for (unsigned f=0;f<MAX_FRAMES;++f) for (unsigned c=0;c<MAX_CHANNELS;++c)
                tracks[t]->SetFramePattern(f,c,c<2 && f<3 ? f : (f*17+c*7)%256);
            // Hidden allocated note row must not disqualify visible-empty slot 3.
            tracks[t]->GetPatternData(0,3,200)->EffParam[3]=173;
            for (auto frame:{0U,1U,1U,2U,1000U}) {
                auto mark=std::make_unique<CBookmark>(frame,frame==2 ? 400U : 4294967295U);
                mark->m_sName=frame==0 ? "" : std::string("\xff\0x",3);
                mark->m_Highlight={-2147483647-1,2147483647,-7}; mark->m_bPersist=frame%2;
                if (!marks[t].AddBookmark(mark.release())) throw std::bad_alloc();
            }
        }
    }
    auto AgentLifetime() const { return life; }
    unsigned GetTrackCount() const { return 2; }
    int GetChannelCount() const { return 2; }
    unsigned GetPatternLength(unsigned t) const { return tracks[t]->GetPatternLength(); }
    unsigned GetFrameCount(unsigned t) const { return tracks[t]->GetFrameCount(); }
    unsigned GetPatternAtFrame(unsigned t,unsigned f,unsigned c) const { return tracks[t]->GetFramePattern(f,c); }
    void SetPatternAtFrame(unsigned t,unsigned f,unsigned c,unsigned p) { tracks[t]->SetFramePattern(f,c,p); ++writes; }
    void SetExceededFlag() { exceeded=true; }
    FrameBatch::State CaptureFrameBatch(unsigned t) const {
        FrameBatch::State s; tracks[t]->CaptureFrameTable(s);
        for (unsigned c=0;c<2;++c) for (unsigned p=0;p<256;++p)
            if (tracks[t]->IsPatternEmpty(c,p)) s.empty[c][p/8]|=static_cast<unsigned char>(1U<<(p%8));
        s.bookmarks=marks[t].SnapshotFrameBatch(); return s;
    }
    bool MatchesFrameBatchBookmarks(unsigned t,const std::vector<FrameBatch::Bookmark> &expected) const noexcept {
        return t<tracks.size() && marks[t].MatchesFrameBatch(expected);
    }
    bool MatchesFrameBatchState(unsigned t,const FrameBatch::State &s) const noexcept {
        if (!tracks[t]->MatchesFrameTable(s) || !marks[t].MatchesFrameBatch(s.bookmarks)) return false;
        for (unsigned c=0;c<2;++c) for (unsigned p=0;p<256;++p)
            if (tracks[t]->IsPatternEmpty(c,p)!=static_cast<bool>(s.empty[c][p/8]&(1U<<(p%8)))) return false;
        return true;
    }
    FrameBatchStorage PrepareFrameBatchStorage(unsigned t,const FrameBatch::State &before,const FrameBatch::State &after) const {
        if (!MatchesFrameBatchState(t,before)) throw std::invalid_argument("baseline");
        FrameBatchStorage s; s.baseline=before; s.alternate=after.physical; s.frames=after.frames;
        s.bookmarks=CBookmarkCollection::PrepareFrameBatch(after.bookmarks); return s;
    }
    bool ExchangeFrameBatchStorage(unsigned t,FrameBatchStorage &s) noexcept {
        tracks[t]->ExchangeFrameTable(s.alternate,s.frames); marks[t].ExchangeFrameBatch(s.bookmarks); ++writes; return true;
    }
    void SetModifiedFlag() { modified=true; }
    void UpdateAllViews(void *,int) { ++updates; if (mode==19) throw std::runtime_error("notify"); }
    void Clamp(unsigned t,unsigned count) {
        if (selected!=t) return;
        cursor=LocalAgentFrameBatch::SafeFrame(cursor,count);
        if (LocalAgentFrameBatch::UnsafeSelection(start,end,count)) { selecting=false; start=end=cursor; }
    }
    std::uint64_t Fingerprint() const {
        std::uint64_t h=1469598103934665603ULL;
        const auto read=PatternReader(ConstPatternReader{});
        for (const auto &track:tracks) for (unsigned c=0;c<MAX_CHANNELS;++c)
            for (unsigned p=0;p<MAX_PATTERN;++p) {
                const CPatternData &data=*track;
                const auto *notes=(data.*read)(c,p,0);
                // Presence is part of the oracle: empty allocated and absent
                // slots must remain distinguishable without creating storage.
                h=(h^static_cast<unsigned>(notes!=nullptr))*1099511628211ULL;
                // An absent slot has no note bytes; its marker completely describes
                // it. Visit every row of all allocated slots, including hidden rows.
                if (!notes) continue;
                for (unsigned row=0;row<MAX_PATTERN_LENGTH;++row) {
                    const stChanNote &n=notes[row];
                    // Hash named fields only, never padding; no string allocation.
                    const unsigned char fields[]={n.Note,n.Octave,n.Instrument,n.Vol,
                        static_cast<unsigned char>(n.EffNumber[0]),n.EffParam[0],
                        static_cast<unsigned char>(n.EffNumber[1]),n.EffParam[1],
                        static_cast<unsigned char>(n.EffNumber[2]),n.EffParam[2],
                        static_cast<unsigned char>(n.EffNumber[3]),n.EffParam[3]};
                    for (auto byte:fields) h=(h^byte)*1099511628211ULL;
                }
            }
        return h;
    }
    std::string Status(const History &h) const {
        return "{\"ok\":true,\"document_id\":\""+life->identity+"\",\"history\":"+std::to_string(h.GetUndoLevel())+
            ",\"redo\":"+std::to_string(h.GetRedoLevel())+",\"note_arrays\":"+std::to_string(noteArrays)+
            ",\"writes\":"+std::to_string(writes)+",\"updates\":"+
            std::to_string(updates)+",\"actions\":"+std::to_string(life->actions)+",\"modified\":"+(modified?"true":"false")+
            ",\"exceeded\":"+(exceeded?"true":"false")+",\"cursor\":"+std::to_string(cursor)+",\"selected\":"+
            std::to_string(selected)+",\"selecting\":"+(selecting?"true":"false")+",\"note_fingerprint\":\""+
            std::to_string(Fingerprint())+"\",\"hidden_cell\":\""+LocalAgentEdit::Encode(*((*tracks[0]).*PatternReader(ConstPatternReader{}))(0,3,200))+"\"}";
    }
};
Document *navigation=nullptr;
void Clamp(CMainFrame *,unsigned track,unsigned count) { navigation->Clamp(track,count); }
}
int main() {
    std::signal(SIGTERM,Stop);
    auto &bridge=LocalAgentBridge();
    if (bridge.StartFromEnvironment()!=AgentBridge::StartResult::Started) return 2;
    Document doc; History history; navigation=&doc;
    std::shared_ptr<LocalAgentEdit::Lifetime> historyLife;
    std::cout<<"ready"<<std::endl;
    auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(25);
    while (running && std::chrono::steady_clock::now()<deadline) {
        bridge.Poll([&] { return doc.Status(history); },[&](const LocalAgentInspection::Request &r) -> std::string {
            if (r.kind==LocalAgentInspection::Kind::Macro && r.slot==63) {
                if (r.selector==44) return std::string("{\"ok\":true,\"can_undo\":")+
                    (history.CanUndo()?"true":"false")+",\"can_redo\":"+
                    (history.CanRedo()?"true":"false")+"}";
                if (r.selector==1 || r.selector==2) {
                    Guard guard(doc.mode==25);
                    if (historyLife && historyLife->stale) { history.Clear(); historyLife.reset(); }
                    else if (r.selector==1) {
                        if (auto *a=history.PopUndo()) a->Undo(nullptr);
                        if (history.GetUndoLevel()==0 && !doc.exceeded) doc.modified=false;
                    } else if (auto *a=history.PopRedo()) a->Redo(nullptr);
                } else {
                    doc.mode=r.selector;
                    if (r.selector==30) for (unsigned p=0;p<256;++p) doc.tracks[0]->GetPatternData(0,p,0)->Note=1;
                    if (r.selector==31) doc.tracks[0]->SetFrameCount(256);
                    if (r.selector==32) doc.tracks[0]->SetFrameCount(1);
                    if (r.selector==33) doc.marks[0].GetBookmark(4)->m_iFrame=4294967295U;
                    if (r.selector==34) { doc.life->Invalidate(); doc.life=std::make_shared<LocalAgentEdit::Lifetime>(); doc.life->identity="22222222222222222222222222222222"; }
                    if (r.selector==35) { doc.cursor=2; doc.start=0; doc.end=5; doc.selecting=true; }
                    if (r.selector==36) doc.selected=1;
                    if (r.selector==40) doc.marks[0].GetBookmark(0)->m_sName=std::string(150000,'x');
                    if (r.selector==41 || r.selector==42 || r.selector==43) {
                        auto *mark=doc.marks[r.selector==43?1:0].GetBookmark(0);
                        mark->m_sName=r.selector==42 ? std::string{} : std::string("later\0edit",10);
                        doc.SetModifiedFlag(); doc.SetExceededFlag(); doc.UpdateAllViews(nullptr,0);
                    }
                }
                return "{\"ok\":true}";
            }
            if (doc.mode==9) return LocalAgentEdit::Error("busy");
            if (doc.mode==10) return LocalAgentEdit::Error("not_loaded");
            if (r.kind==LocalAgentInspection::Kind::SetFramePattern) {
                unsigned before=0;
                if (auto *error=LocalAgentFramePattern::Prepare(r.framePattern,doc,before)) return LocalAgentEdit::Error(error);
                auto reply=LocalAgentFramePattern::Result(r.framePattern,before);
                if (before==r.framePattern.pattern) return reply;
                history.PrepareCapacity();
                auto action=std::make_unique<LocalAgentFramePatternAction<Document>>(doc,r.framePattern,before,1);
                auto *recorded=action.get();
                if (!recorded->SaveState(nullptr)) return LocalAgentEdit::Error("conflict");
                history.Push(action.release()); historyLife=doc.life; recorded->Commit(); return reply;
            }
            if (r.kind!=LocalAgentInspection::Kind::EditFrames && r.kind!=LocalAgentInspection::Kind::FrameContext)
                return LocalAgentEdit::Error("unknown_command");
            const auto &q=r.frames;
            LocalAgentFrameBatch::Plan plan; std::string reply;
            using Batch=LocalAgentFrameBatchAction<Document>;
            std::unique_ptr<Batch> action;
            try {
                const char *error=q.context ? LocalAgentFrameBatch::Capture(q,doc,plan) : LocalAgentFrameBatch::Prepare(q,doc,plan);
                if (error) return LocalAgentEdit::Error(error);
                reply=LocalAgentFrameBatch::Result(q,doc,plan);
                if (reply.empty()) return LocalAgentEdit::Error("too_large");
                if (q.context || !plan.changed) return reply;
                auto storage=doc.PrepareFrameBatchStorage(q.track,plan.before,plan.after);
                if (doc.mode==12) throw std::bad_alloc();
                history.PrepareCapacity();
                action=std::make_unique<Batch>(doc,q,plan,std::move(storage),1,Clamp);
            } catch (const std::bad_alloc &) { return LocalAgentEdit::Error("allocation_failed"); }
            catch (const std::invalid_argument &) { return LocalAgentEdit::Error("conflict"); }
            auto *recorded=action.get();
            try {
                Guard guard(doc.mode==25);
                recorded->SaveUndoState(nullptr);
                if (!recorded->SaveState(nullptr)) return LocalAgentEdit::Error("conflict");
                recorded->Redo(nullptr); recorded->SaveRedoState(nullptr);
                if (history.GetUndoLevel()==History::MAX_LEVELS) doc.exceeded=true;
                history.Push(action.release()); historyLife=doc.life;
                if (doc.mode==17) throw std::runtime_error("recorded");
                if (!recorded->Commit() || doc.mode==20 || !doc.MatchesFrameBatchState(q.track,plan.after))
                    return LocalAgentEdit::Error("outcome_unknown");
            } catch (...) { return LocalAgentEdit::Error("outcome_unknown"); }
            return reply;
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    bridge.Stop();
}
