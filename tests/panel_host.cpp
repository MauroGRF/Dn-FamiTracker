// Portable TCP host for the agent panel: real bridge and session, no window.
// stdin commands act as the user; each prints one JSON line.
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include <chrono>
#include <iostream>
#include <mutex>
#include <random>
#include <thread>

int main()
{
	AgentBridge bridge;
	if (bridge.StartFromEnvironment() != AgentBridge::StartResult::Started) return 2;
	LocalAgentPanel::Session session(std::random_device{}());
	std::mutex guard;
	bool running = true, ticking = true;
	std::thread loop([&] {
		for (;;) {
			{
				std::lock_guard<std::mutex> lock(guard);
				if (!running) return;
				if (ticking) {
					bridge.Poll([] { return std::string("{\"ok\":true}"); },
						[&](const LocalAgentInspection::Request &r) {
							return r.kind == LocalAgentInspection::Kind::Panel ? session.Handle(r.panel) :
								LocalAgentInspection::Error("not_loaded");
						});
				}
			}
			std::this_thread::sleep_for(std::chrono::milliseconds(1));
		}
	});
	std::cout << "{\"write\":" << (bridge.AllowWrite() ? "true" : "false") << "}" << std::endl;
	std::string line;
	while (std::getline(std::cin, line)) {
		std::lock_guard<std::mutex> lock(guard);
		bool accepted = true;
		if (line.compare(0, 7, "submit ") == 0) accepted = session.Submit(line.substr(7));
		else if (line.compare(0, 5, "fill ") == 0) accepted = session.Submit(std::string(std::stoul(line.substr(5)), 'x'));
		else if (line.compare(0, 6, "agent ") == 0) accepted = session.SelectAgent(line.substr(6));
		else if (line == "cancel") session.Cancel();
		else if (line == "new") session.NewConversation();
		else if (line.compare(0, 5, "tick ") == 0)
			for (auto n = std::stoul(line.substr(5)); n; --n) session.Tick();
		const auto text = session.TakeText();
		std::cout << "{\"accepted\":" << (accepted ? "true" : "false") <<
			",\"state\":" << static_cast<int>(session.GetState()) <<
			",\"cancelling\":" << (session.Cancelling() ? "true" : "false") <<
			",\"connected\":" << (session.Connected() ? "true" : "false") <<
			",\"outcome\":" << static_cast<int>(session.TakeOutcome()) <<
			",\"agent\":\"" << session.Agent() << "\",\"agents\":" << session.Agents().size() <<
			",\"activity\":\"" << session.Activity() << "\",\"text\":\"";
		const char digits[] = "0123456789abcdef";
		for (const char c : text) std::cout << digits[static_cast<unsigned char>(c) >> 4] << digits[c & 15];
		std::cout << "\"}" << std::endl;
	}
	{ std::lock_guard<std::mutex> lock(guard); running = false; }
	loop.join();
	return 0;
}
