// Synthetic provider: exercises production transport/parser/serializer, not native APIs.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#if __has_include("LocalAgentInstrumentInspection.h")
#include "LocalAgentInstrumentInspection.h"
#define INSTRUMENT_INSPECTION_AVAILABLE
#endif
#include <chrono>
#include <csignal>
#include <iostream>
#include <thread>
namespace {
volatile std::sig_atomic_t running = 1;
void StopHost(int) { running = 0; }
#ifdef INSTRUMENT_INSPECTION_AVAILABLE
struct Provider {
    unsigned slot = 0, reads = 0;
    const char *Load(unsigned s) {
        slot = s;
        return s == 0 || s == 3 || s == 7 || s == 11 || s == 31 || s == 63 ? nullptr : "missing_instrument";
    }
    unsigned Type() const {
        return slot == 0 ? 1 : slot == 3 ? 2 : slot == 7 ? 3 : slot == 11 ? 4 : slot == 31 ? 5 : 6;
    }
    std::u16string Name() { ++reads; return slot == 63 ? std::u16string(127, u'\uffff') : u"caf\u00e9 \"\\\n\U0001f3b5"; }
    LocalAgentInspection::MacroData Macro(unsigned type) {
        if (type == 2) return {false, Type() == 4 ? -1 : 127, 0, ~0U, ~0U, 0, false};
        return {type != 1 && type != 3, Type() == 4 ? -1 : 127, type == 1 ? 0U : 252U,
                251, 250, 3, true};
    }
    int SequenceItem(unsigned, unsigned i) { ++reads; return i % 2 ? 127 : -128; }
    LocalAgentInspection::DpcmData Dpcm(unsigned key) {
        ++reads;
        return {key == 0 ? 1U : key == 95 ? 64U : 0U, 255, true, 255, 255};
    }
    unsigned Patch() { ++reads; return 15; }
    unsigned Register(unsigned i) { ++reads; return 255 - i; }
    unsigned WaveSize() const { return Type() == 5 ? 236 : 64; }
    unsigned WaveCount() const { return 64; }
    unsigned WavePosition() const { return 17; }
    unsigned WaveItem(unsigned w, unsigned i) { ++reads; return Type() == 5 ? (w + i) % 16 : i % 64; }
    unsigned ModItem(unsigned i) { ++reads; return i % 8; }
    unsigned ModSpeed() const { return 4095; }
    unsigned ModDepth() const { return 63; }
    unsigned ModDelay() const { return 255; }
    bool ModEnabled() const { return true; }
};
#endif
}
int main()
{
    std::signal(SIGTERM, StopHost);
    auto &bridge = LocalAgentBridge();
    if (bridge.StartFromEnvironment() != AgentBridge::StartResult::Started) return 2;
#ifdef INSTRUMENT_INSPECTION_AVAILABLE
    Provider provider;
#endif
    std::cout << "ready" << std::endl;
    auto end = std::chrono::steady_clock::now() + std::chrono::seconds(12);
    while (running && std::chrono::steady_clock::now() < end) {
        bridge.Poll([&] {
            return std::string("{\"ok\":true,\"protocol\":1,\"modified\":false,\"allocations\":0,\"reads\":") +
#ifdef INSTRUMENT_INSPECTION_AVAILABLE
                std::to_string(provider.reads) + "}";
#else
                "0}";
#endif
        }, [&](const LocalAgentInspection::Request &r) {
#ifdef INSTRUMENT_INSPECTION_AVAILABLE
            return LocalAgentInspection::InstrumentSnapshot(r, provider);
#else
            (void)r;
            return LocalAgentInspection::Error("unknown_command");
#endif
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    bridge.Stop();
}
