// Portable synthetic storage; production TCP, parser, encoding and effect resolver.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include <chrono>
#include <csignal>
#include <iostream>
#include <map>
#include <thread>
namespace {
volatile std::sig_atomic_t running = 1;
void Stop(int) { running = 0; }
struct Cell {
    unsigned char Note = 0, Octave = 0, Instrument = 64, Vol = 16;
    unsigned char EffNumber[4] {}, EffParam[4] {};
};
struct Document {
    mutable unsigned int reads = 0;
    unsigned int writes = 0, active = 0;
    bool modified = false;
    std::map<unsigned int, Cell> backing;
    std::shared_ptr<LocalAgentEdit::Lifetime> life = std::make_shared<LocalAgentEdit::Lifetime>();
    Document() {
        life->identity = std::string(32, 'a');
        for (unsigned int i = 0; i < 256; ++i) {
            Cell n;
            n.Note = i; n.Octave = i + 1; n.Instrument = i + 2; n.Vol = i + 3;
            for (int e = 0; e < 4; ++e) { n.EffNumber[e] = i + e; n.EffParam[e] = 255 - i - e; }
            Store(i, n);
        }
    }
    void Store(unsigned int key, const Cell &cell) {
        backing.insert_or_assign(key, cell);
        ++writes;
        modified = true;
    }
    // Deliberately no GetDataAtPattern / mutable pattern getter in this fixture.
    unsigned int GetSongTempo(unsigned int) const { return 150; }
    unsigned int GetSongSpeed(unsigned int) const { return 6; }
    bool GetSongGroove(unsigned int) const { return false; }
    unsigned int GetTrackCount() const { return active == 12 ? 0 : active == 13 ? 65 : 20; }
    int GetChannelCount() const { return active == 2 ? 5 : active == 3 ? 0 : active == 4 ? 29 : active == 19 ? -1 : 28; }
    unsigned int GetFrameCount(unsigned int t) const { return t == 5 ? 0 : t == 6 ? 257 : 3; }
    unsigned int GetPatternLength(unsigned int t) const { return t == 0 ? 64 : t == 7 ? 0 : t == 8 ? 257 : 256; }
    unsigned int GetChannelType(unsigned int c) const { return active == 17 && c == 4 ? static_cast<unsigned int>(CHANNELS) : c; }
    unsigned int GetChipType(unsigned int c) const {
        if (active == 18 && c == 4) return 3;
        return c == 19 ? SNDCHIP_FDS : c >= 26 ? SNDCHIP_S5B : c >= 20 ? SNDCHIP_VRC7 : c >= 11 && c <= 18 ? SNDCHIP_N163 : 0;
    }
    unsigned int GetEffColumns(unsigned int t, unsigned int c) const { return t == 9 ? 4 : c % 4; }
    unsigned int GetPatternAtFrame(unsigned int t, unsigned int f, unsigned int c) const { return t == 10 ? 256 : f == 2 ? 254 : c + f; }
    const std::shared_ptr<LocalAgentEdit::Lifetime> &AgentLifetime() const { return life; }
    bool ReadPatternNote(unsigned int t, unsigned int p, unsigned int c, unsigned int r, Cell *n) const {
        ++reads;
        if (t == 11 && r == 1) return false;
        if (p == 254) { *n = Cell {}; return true; }
        auto it = backing.find((r + p + c) % 256);
        if (it == backing.end()) return false;
        *n = it->second;
        return true;
    }
};
}
int main() {
    std::signal(SIGTERM, Stop);
    auto &bridge = LocalAgentBridge();
    if (bridge.StartFromEnvironment() != AgentBridge::StartResult::Started) return 2;
    Document doc;
    std::cout << "ready" << std::endl;
    while (running) {
        bridge.Poll([&] {
            unsigned int fingerprint = 0;
            for (const auto &entry : doc.backing)
                for (char c : LocalAgentEdit::Encode(entry.second)) fingerprint = fingerprint * 33U + c;
            return "{\"ok\":true,\"reads\":" + std::to_string(doc.reads) +
                ",\"writes\":" + std::to_string(doc.writes) + ",\"modified\":" + (doc.modified ? "true" : "false") + ",\"backing\":" + std::to_string(doc.backing.size()) + ",\"fingerprint\":" + std::to_string(fingerprint) + "}";
        }, [&](const LocalAgentInspection::Request &r) {
            // Deliberately invalid callback outputs exercise production reply validation.
            if (r.track == 60 || r.matrix.track == 60) {
                auto size = r.kind == LocalAgentInspection::Kind::FrameMatrix ? r.matrix.start : r.start;
                return std::string("{\"pad\":\"") + std::string(size - 10, 'x') + "\"}";
            }
            if (r.matrix.track == 61) return std::string("{\"pad\":\"bad\nline\"}");
            if (r.kind == LocalAgentInspection::Kind::FrameMatrix) {
                doc.active = r.matrix.track;
                if (doc.active == 15) return LocalAgentEdit::Error("busy");
                if (doc.active == 65534) return LocalAgentEdit::Error("not_loaded");
                doc.life->identity = doc.active == 14 ? "" : std::string(32, 'a');
                return LocalAgentFrameInspection::Snapshot<Cell>(r.matrix, doc, GetEffectFromChar);
            }
            doc.active = 0;
            return LocalAgentInspection::Snapshot<Cell>(r, doc);
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    bridge.Stop();
}
