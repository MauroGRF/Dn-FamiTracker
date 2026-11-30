#include "LocalAgentBridge.h"
#include <chrono>
#include <csignal>

namespace {
volatile std::sig_atomic_t running = 1;
void StopHost(int) { running = 0; }
}
#include <iostream>
#include <thread>

int main()
{
	std::signal(SIGTERM, StopHost);
	auto &bridge = LocalAgentBridge();
	auto result = bridge.StartFromEnvironment();
	if (result != AgentBridge::StartResult::Started) {
		std::cout << (result == AgentBridge::StartResult::Disabled ? "disabled" : "unavailable") << std::endl;
		return result == AgentBridge::StartResult::Disabled ? 0 : 2;
	}
	std::cout << "ready" << std::endl;
	auto end = std::chrono::steady_clock::now() + std::chrono::seconds(12);
	while (running && std::chrono::steady_clock::now() < end) {
		bridge.Poll([] { return std::string("{\"ok\":true,\"protocol\":1,\"loaded\":false}"); });
		std::this_thread::sleep_for(std::chrono::milliseconds(5));
	}
	bridge.Stop();
}
