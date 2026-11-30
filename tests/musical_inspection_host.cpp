// Synthetic document only. Production parsing, bounds and serialization are shared.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include <chrono>
#include <csignal>
#include <iostream>
#include <thread>
namespace {
volatile std::sig_atomic_t running = 1;
void StopHost(int) { running = 0; }
struct SyntheticNote {
    unsigned char Note = 0, Octave = 0, Instrument = 64, Vol = 16;
    unsigned char EffNumber[4] {}, EffParam[4] {};
};
struct Document {
    mutable unsigned int reads = 0;
    unsigned int GetTrackCount() const { return 2; }
    int GetChannelCount() const { return 5; }
    unsigned int GetPatternLength(unsigned int t) const { return t == 0 ? 256 : 7; }
    unsigned int GetFrameCount(unsigned int) const { return 19; }
    unsigned int GetSongTempo(unsigned int t) const { return 150 + t; }
    unsigned int GetSongSpeed(unsigned int) const { return 6; }
    bool GetSongGroove(unsigned int t) const { return t == 1; }
    unsigned int GetChannelType(unsigned int c) const { ++reads; return c + 10; }
    unsigned int GetChipType(unsigned int c) const { ++reads; return 1U << c; }
    unsigned int GetEffColumns(unsigned int, unsigned int c) const { ++reads; return c % 4; }
    unsigned int GetPatternAtFrame(unsigned int t, unsigned int f, unsigned int c) const
    { ++reads; return (t * 50 + c * 20 + f) % 256; }
    bool ReadPatternNote(unsigned int, unsigned int p, unsigned int, unsigned int r, SyntheticNote *n) const
    {
        ++reads;
        if (p == 254) return true; // unallocated, blank value; no allocating getter
        n->Note = p == 253 ? 255 : (r == 0 ? 0 : 12 + r);
        n->Octave = p == 253 ? 255 : r;
        n->Instrument = 255;
        n->Vol = p == 253 ? 255 : 16;
        const unsigned char ids[] = {0, 1, 26, 255}, params[] = {0, 255, 128, 255};
        for (int i = 0; i < 4; ++i) {
            n->EffNumber[i] = p == 253 ? 255 : ids[i];
            n->EffParam[i] = p == 253 ? 255 : params[i];
        }
        return true;
    }
};
}
int main()
{
    std::signal(SIGTERM, StopHost);
    auto &bridge = LocalAgentBridge();
    if (bridge.StartFromEnvironment() != AgentBridge::StartResult::Started) return 2;
    Document doc;
    std::cout << "ready" << std::endl;
    auto end = std::chrono::steady_clock::now() + std::chrono::seconds(12);
    while (running && std::chrono::steady_clock::now() < end) {
        bridge.Poll([&doc] {
            return "{\"ok\":true,\"protocol\":1,\"loaded\":true,\"modified\":false,\"allocations\":0,\"reads\":" +
                std::to_string(doc.reads) + "}";
        }, [&doc](const LocalAgentInspection::Request &r) {
            return LocalAgentInspection::Snapshot<SyntheticNote>(r, doc);
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    bridge.Stop();
}
