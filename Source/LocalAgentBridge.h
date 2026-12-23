// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <functional>
#include <memory>
#include <string>

namespace LocalAgentInspection { struct Request; }

#ifdef _WIN32
using AgentMediaPath = std::wstring;
#else
using AgentMediaPath = std::string;
#endif

// Single owner: all calls, including the snapshot callback, run on the UI thread.
class AgentBridge {
public:
	enum class StartResult { Disabled, Started, InvalidConfiguration, Unavailable };
	AgentBridge();
	~AgentBridge();
	StartResult StartFromEnvironment();
	void Poll(const std::function<std::string()> &snapshot,
		const std::function<std::string(const LocalAgentInspection::Request &)> &inspect = {});
	void Stop();
	// DNFT_AGENT_MEDIA_DIR read once at startup (launcher, tracker env only);
	// empty when unset or invalid. Never taken from a request.
	const AgentMediaPath &MediaDirectory() const;
	bool Enabled() const;
	bool AllowWrite() const;	// Startup write opt-in; false while disabled.
private:
	struct State;
	std::unique_ptr<State> state;
};

constexpr unsigned int LOCAL_AGENT_BRIDGE_TIMER = 0xD17F;
AgentBridge &LocalAgentBridge();
