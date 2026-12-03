// Real PatternData and BookmarkCollection adapters. CString/PCH are shimmed by
// the Python build, but all constructors, note storage and collections are native.
#include "PatternData.h"
#include "Bookmark.h"
#include "BookmarkCollection.h"
#include "LocalAgentFrameBatch.h"
#include "LocalAgentFrameBatchSelection.h"
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <new>
namespace { bool deny=false; int remaining=-1; }
void *operator new(std::size_t n) {
    if (deny || remaining==0) throw std::bad_alloc();
    if (remaining>0) --remaining;
    if (auto *p=std::malloc(n?n:1)) return p;
    throw std::bad_alloc();
}
void *operator new[](std::size_t n) { return ::operator new(n); }
void operator delete(void *p) noexcept { std::free(p); }
void operator delete[](void *p) noexcept { std::free(p); }
void operator delete(void *p,std::size_t) noexcept { std::free(p); }
void operator delete[](void *p,std::size_t) noexcept { std::free(p); }
int main(int argc,char **argv) {
    assert(argc==2); const std::string mode=argv[1];
    CPatternData track(64); CBookmarkCollection marks;
    track.SetFrameCount(3);
    for (unsigned f=0;f<MAX_FRAMES;++f) for (unsigned c=0;c<MAX_CHANNELS;++c)
        track.SetFramePattern(f,c,(f*19+c*3)%256);
    auto *hidden=track.GetPatternData(27,255,255);
    hidden->Note=99; hidden->EffParam[3]=173;
    for (unsigned frame:{1U,1U,1000U}) {
        auto mark=std::make_unique<CBookmark>(frame,4294967295U);
        mark->m_sName=std::string("\xff\0",2)+std::string(100,'x');
        mark->m_Highlight={-2147483647-1,2147483647,-42}; mark->m_bPersist=true;
        assert(marks.AddBookmark(mark.release()));
    }
    FrameBatch::State before; track.CaptureFrameTable(before); before.bookmarks=marks.SnapshotFrameBatch();
    auto *identity=&marks;
    if (mode=="raw_exchange") {
        auto alternate=before.physical; unsigned count=1;
        alternate[0][27]=254; alternate[255][27]=19;
        auto replacement=CBookmarkCollection::PrepareFrameBatch({});
        deny=true;
        track.ExchangeFrameTable(alternate,count); marks.ExchangeFrameBatch(replacement);
        assert(track.GetFrameCount()==1 && marks.GetCount()==0 && &marks==identity);
        assert(track.GetFramePattern(0,27)==254 && track.GetFramePattern(255,27)==19);
        track.ExchangeFrameTable(alternate,count); marks.ExchangeFrameBatch(replacement);
        assert(track.MatchesFrameTable(before) && marks.MatchesFrameBatch(before.bookmarks));
        assert(track.GetPatternData(27,255,255)==hidden && hidden->Note==99 && hidden->EffParam[3]==173);
        deny=false;
    } else if (mode=="bookmark_clone_failures") {
        bool succeeded=false;
        for (int fail=0;fail<32;++fail) {
            remaining=fail;
            try {
                auto copy=CBookmarkCollection::PrepareFrameBatch(before.bookmarks);
                remaining=-1; succeeded=true;
                assert(copy.size()==3); break;
            } catch (const std::bad_alloc &) { remaining=-1; }
            assert(track.MatchesFrameTable(before) && marks.MatchesFrameBatch(before.bookmarks));
        }
        assert(succeeded);
    } else if (mode=="revalidation") {
        deny=true;
        assert(track.MatchesFrameTable(before) && marks.MatchesFrameBatch(before.bookmarks));
        track.SetFramePattern(255,27,track.GetFramePattern(255,27)^1);
        assert(!track.MatchesFrameTable(before));
        track.SetFramePattern(255,27,before.physical[255][27]);
        marks.GetBookmark(2)->m_iRow=400;
        assert(!marks.MatchesFrameBatch(before.bookmarks));
        deny=false;
    } else if (mode=="native_parity") {
        // Collection native insert/delete conventions, including hidden marks.
        auto planned=before;
        LocalAgentFrameBatch::Request r; r.channels=2;
        r.operations={{'D',1,0,0,{}}};
        assert(!LocalAgentFrameBatch::Transform(r,planned));
        marks.RemoveFrames(1,1);
        assert(marks.MatchesFrameBatch(planned.bookmarks));
        // Physical shift uses all 28 columns; unlike legacy available-channels
        // loops, hidden columns are intentionally included by this API.
        for (unsigned c=0;c<28;++c) assert(planned.physical[1][c]==before.physical[2][c]);
        assert(planned.physical[2]==FrameBatch::Row{});
    } else if (mode=="selection") {
        using namespace LocalAgentFrameBatch;
        assert(SafeFrame(255,1)==0 && SafeFrame(2,2)==1 && SafeFrame(1,256)==1);
        assert(UnsafeSelection(-1,1,3) && UnsafeSelection(0,5,3));
        assert(!UnsafeSelection(0,2,3));
    } else return 2;
    std::cout<<"ok\n";
}
