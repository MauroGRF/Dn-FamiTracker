// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"
#include "FrameBatchStorage.h"
#include <algorithm>
#include <limits>

namespace LocalAgentFrameBatch {
constexpr std::size_t RequestCap=524288, ReplyCap=262144;
struct Operation { char kind=0; unsigned a=0,b=0,c=0; std::vector<unsigned> order; };
struct Request {
    unsigned track=0, frames=0, channels=0;
    std::string identity, expected;
    std::vector<Operation> operations;
    bool allowWrite=false, context=false;
};
// Streaming token cursor: no unbounded token list, no coercion or locale.
class Tokens {
    const std::string &text;
    std::size_t pos=0;
    bool ended=false;
public:
    explicit Tokens(const std::string &s):text(s) {}
    bool Next(std::string &out) {
        if (ended) return false;
        auto end=text.find(' ',pos);
        out=text.substr(pos,end==std::string::npos ? end : end-pos);
        ended=end==std::string::npos;
        pos=ended ? text.size() : end+1;
        return !out.empty();
    }
    bool Number(unsigned &out) { std::string s; return Next(s) && LocalAgentEdit::Decimal(s,out); }
    bool Done() const { return ended; }
};
inline bool Hex(const std::string &s, std::size_t size) {
    if (s.size()!=size) return false;
    for (char c:s) if (LocalAgentEdit::Hex(c)<0) return false;
    return true;
}
inline const char *Parse(const std::string &text, Request &r) {
    if (text.size()>RequestCap) return "too_large";
    Tokens t(text); std::string verb;
    Request q;
    if (!t.Next(verb) || !t.Number(q.track)) return "malformed";
    if (verb=="frame_context") {
        if (!t.Done()) return "malformed";
        q.context=true; r=std::move(q); return nullptr;
    }
    unsigned count=0;
    if (verb!="edit_frames" || !t.Next(q.identity) || !Hex(q.identity,32) ||
            !t.Number(q.frames) || !t.Number(q.channels)) return "malformed";
    if (!q.frames || q.frames>MAX_FRAMES || !q.channels || q.channels>MAX_CHANNELS) return "out_of_range";
    if (!t.Next(q.expected) || !Hex(q.expected,2*q.frames*q.channels) || !t.Number(count)) return "malformed";
    if (!count || count>256) return "out_of_range";
    q.operations.reserve(count);
    unsigned frames=q.frames;
    for (unsigned i=0;i<count;++i) {
        std::string op; Operation o;
        if (!t.Next(op) || op.size()!=1) return "malformed";
        o.kind=op[0];
        if (o.kind=='R') {
            unsigned n=0;
            if (!t.Number(n) || n!=frames) return "malformed";
            std::array<bool,MAX_FRAMES> seen {};
            o.order.reserve(n);
            for (unsigned j=0;j<n;++j) {
                unsigned index=0;
                if (!t.Number(index) || index>=frames || seen[index]) return "malformed";
                seen[index]=true; o.order.push_back(index);
            }
        } else {
            if (o.kind!='S' && o.kind!='I' && o.kind!='D' && o.kind!='M') return "malformed";
            if (!t.Number(o.a)) return "malformed";
            if ((o.kind=='S' || o.kind=='M') && !t.Number(o.b)) return "malformed";
            if (o.kind=='S' && !t.Number(o.c)) return "malformed";
            if (o.a>=frames || (o.kind=='M' && o.b>=frames) ||
                    (o.kind=='S' && (o.b>=q.channels || o.c>=MAX_PATTERN))) return "out_of_range";
            if (o.kind=='I') { if (frames==MAX_FRAMES) return "frame_limit"; ++frames; }
            if (o.kind=='D') { if (frames==1) return "frame_limit"; --frames; }
        }
        q.operations.push_back(std::move(o));
    }
    if (!t.Done()) return "malformed";
    r=std::move(q); return nullptr;
}
inline std::string Bytes(const unsigned char *data,std::size_t size) {
    static constexpr char hex[]="0123456789abcdef";
    std::string out(size*2,'0');
    for (std::size_t i=0;i<size;++i) { out[2*i]=hex[data[i]>>4]; out[2*i+1]=hex[data[i]&15]; }
    return out;
}
inline std::string Order(const FrameBatch::State &s,unsigned channels) {
    std::string out; out.reserve(s.frames*channels*2);
    for (unsigned f=0;f<s.frames;++f) out+=Bytes(s.physical[f].data(),channels);
    return out;
}
inline std::string StateJSON(const FrameBatch::State &s,unsigned channels) {
    std::string out="{\"frame_count\":"+std::to_string(s.frames)+",\"order\":\""+Order(s,channels)+"\",\"physical_order\":\"";
    for (const auto &row:s.physical) out+=Bytes(row.data(),row.size());
    out+="\",\"empty_patterns\":[";
    for (unsigned c=0;c<channels;++c) { if (c) out+=','; out+='"'+Bytes(s.empty[c].data(),32)+'"'; }
    out+="],\"bookmarks\":[";
    bool first=true;
    for (const auto &b:s.bookmarks) {
        if (!first) out+=',';
        first=false;
        out+="{\"frame\":"+std::to_string(b.frame)+",\"row\":"+std::to_string(b.row)+",\"highlight\":["+
            std::to_string(b.highlight[0])+","+std::to_string(b.highlight[1])+","+std::to_string(b.highlight[2])+
            "],\"persist\":"+(b.persist?"true":"false")+",\"name_hex\":\""+
            Bytes(reinterpret_cast<const unsigned char *>(b.name.data()),b.name.size())+"\"}";
        // Bound output without imposing an arbitrary bookmark count limit.
        if (out.size()>=ReplyCap) return {};
    }
    out+="]}";
    return out.size()<ReplyCap ? out : std::string {};
}
struct Plan {
    FrameBatch::State before,after;
    unsigned channels=0,tracks=0,length=0;
    bool changed=false;
};
template<class Doc> const char *Capture(const Request &r,const Doc &doc,Plan &p) {
    auto life=doc.AgentLifetime();
    if (!life || life->stale || !Hex(life->identity,32)) return "identity_failed";
    const auto tracks=doc.GetTrackCount(); const auto channels=doc.GetChannelCount();
    if (!tracks || tracks>MAX_TRACKS || channels<=0 || channels>MAX_CHANNELS) return "snapshot_failed";
    if (r.track>=tracks) return "out_of_range";
    const auto frames=doc.GetFrameCount(r.track), length=doc.GetPatternLength(r.track);
    if (!frames || frames>MAX_FRAMES || !length || length>MAX_PATTERN_LENGTH) return "snapshot_failed";
    p.channels=static_cast<unsigned>(channels); p.tracks=tracks; p.length=length;
    p.before=doc.CaptureFrameBatch(r.track);
    return p.before.frames==frames ? nullptr : "snapshot_failed";
}
inline const char *Transform(const Request &r,FrameBatch::State &s) {
    for (const auto &op:r.operations) {
        if (op.kind=='S') { s.physical[op.a][op.b]=static_cast<unsigned char>(op.c); continue; }
        if (op.kind=='I') {
            const unsigned at=op.a+1;
            FrameBatch::Row row {};
            for (unsigned c=0;c<r.channels;++c) {
                std::array<bool,MAX_PATTERN> used {};
                for (unsigned f=0;f<s.frames;++f) used[s.physical[f][c]]=true;
                unsigned p=0;
                while (p<MAX_PATTERN && (used[p] || !(s.empty[c][p/8]&(1U<<(p%8))))) ++p;
                if (p==MAX_PATTERN) return "no_free_pattern";
                row[c]=static_cast<unsigned char>(p);
            }
            for (const auto &b:s.bookmarks)
                if (b.frame>=at && b.frame==(std::numeric_limits<std::uint32_t>::max)()) return "out_of_range";
            for (auto &b:s.bookmarks) if (b.frame>=at) ++b.frame;
            for (unsigned f=s.frames;f>at;--f) s.physical[f]=s.physical[f-1];
            s.physical[at]=row; ++s.frames;
        } else if (op.kind=='D') {
            s.bookmarks.erase(std::remove_if(s.bookmarks.begin(),s.bookmarks.end(),
                [&](const FrameBatch::Bookmark &b) { return b.frame==op.a; }),s.bookmarks.end());
            for (auto &b:s.bookmarks) if (b.frame>op.a) --b.frame;
            for (unsigned f=op.a;f+1<s.frames;++f) s.physical[f]=s.physical[f+1];
            s.physical[--s.frames]={};
        } else {
            std::array<unsigned,MAX_FRAMES> order {}, inverse {};
            for (unsigned f=0;f<s.frames;++f) order[f]=f;
            if (op.kind=='M') {
                const auto old=order[op.a];
                if (op.a<op.b) for (unsigned f=op.a;f<op.b;++f) order[f]=order[f+1];
                else for (unsigned f=op.a;f>op.b;--f) order[f]=order[f-1];
                order[op.b]=old;
            } else std::copy(op.order.begin(),op.order.end(),order.begin());
            auto table=s.physical;
            for (unsigned f=0;f<s.frames;++f) { s.physical[f]=table[order[f]]; inverse[order[f]]=f; }
            for (auto &b:s.bookmarks) if (b.frame<s.frames) b.frame=inverse[b.frame];
        }
    }
    return nullptr;
}
template<class Doc> const char *Prepare(const Request &r,const Doc &doc,Plan &p) {
    if (!r.allowWrite) return "write_disabled";
    if (auto *e=Capture(r,doc,p)) return e;
    if (r.identity!=doc.AgentLifetime()->identity || r.frames!=p.before.frames || r.channels!=p.channels ||
            r.expected!=Order(p.before,p.channels)) return "conflict";
    p.after=p.before;
    if (auto *e=Transform(r,p.after)) return e;
    p.changed=!p.before.StructureEquals(p.after);
    return nullptr;
}
template<class Doc> std::string Result(const Request &r,const Doc &doc,const Plan &p) {
    std::string out="{\"ok\":true,\"protocol\":1,\"document_id\":\""+doc.AgentLifetime()->identity+
        "\",\"track\":"+std::to_string(r.track)+",\"track_count\":"+std::to_string(p.tracks)+
        ",\"channel_count\":"+std::to_string(p.channels)+",\"physical_channel_count\":"+std::to_string(MAX_CHANNELS)+
        ",\"pattern_length\":"+std::to_string(p.length);
    auto before=StateJSON(p.before,p.channels);
    if (before.empty()) return {};
    if (r.context) out+=",\"write_enabled\":"+std::string(r.allowWrite?"true":"false")+",\"state\":"+before;
    else {
        auto after=StateJSON(p.after,p.channels);
        if (after.empty()) return {};
        out+=",\"changed\":"+std::string(p.changed?"true":"false")+",\"before\":"+before+",\"after\":"+after;
    }
    out+='}';
    return out.size()+1<=ReplyCap ? out : std::string {};
}
} // namespace LocalAgentFrameBatch
