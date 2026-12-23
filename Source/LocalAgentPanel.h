// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"
#include <algorithm>
#include <string>
#include <vector>

// Prompt panel state, UI thread only. The panel queues one prompt; an external helper
// polls for it over the bridge, runs the agent and sends text back. The tracker never
// starts a process, contacts a provider or stores the conversation.
namespace LocalAgentPanel {
constexpr size_t MaxPrompt = 4000;	// UTF-8 bytes
constexpr size_t MaxText = 4096;	// UTF-8 bytes in one panel_text
constexpr size_t MaxPending = 1 << 20;	// Received text the window has not shown yet
constexpr size_t MaxNames = 80;	// Bytes of all agent names; fits the small request limit
constexpr size_t MaxActivity = 64;	// Bytes of one panel_activity
constexpr size_t ReadChunk = 800;	// Prompt bytes in one panel_read reply
constexpr size_t RequestCap = 16384;	// Credential, tab and terminal LF included
constexpr unsigned int ConnectedTicks = 60;	// 3 s of the 50 ms bridge timer
constexpr unsigned int LostTicks = 300;	// 15 s

enum class Verb { Poll, Agents, Read, Start, Activity, Text, End };
enum class State { Idle, Queued, Running };
enum class Outcome { None, Done, Failed, Cancelled, Lost };

struct Request {
	Verb verb = Verb::Poll;
	unsigned int id = 0, offset = 0;
	std::string text;
	std::vector<std::string> names;
	Outcome outcome = Outcome::None;
};

inline bool IsVerb(const std::string &verb)
{
	return verb == "panel_poll" || verb == "panel_read" || verb == "panel_start" ||
		verb == "panel_text" || verb == "panel_end" || verb == "panel_agents" || verb == "panel_activity";
}

// Lowercase hexadecimal to plain text for a window: control bytes are rejected,
// except tab and line feed when lines are allowed.
inline const char *Decode(const std::string &hex, size_t limit, bool lines, std::string &text)
{
	if (hex.size() % 2) return "malformed";
	if (hex.size() > 2 * limit) return "too_large";
	std::string decoded;
	decoded.reserve(hex.size() / 2);
	for (size_t i = 0; i < hex.size(); i += 2) {
		const int high = LocalAgentEdit::Hex(hex[i]), low = LocalAgentEdit::Hex(hex[i + 1]);
		if (high < 0 || low < 0) return "malformed";
		const auto byte = static_cast<unsigned char>(high * 16 + low);
		if ((byte < 32 && !(lines && (byte == '\t' || byte == '\n'))) || byte == 127) return "malformed";
		decoded += static_cast<char>(byte);
	}
	text = std::move(decoded);
	return nullptr;
}

// One unique name per line.
inline const char *ParseNames(const std::string &hex, std::vector<std::string> &names)
{
	std::string text;
	if (const char *error = Decode(hex, MaxNames, true, text)) return error;
	for (size_t start = 0;;) {
		const auto end = text.find('\n', start);
		const auto name = text.substr(start, end == std::string::npos ? end : end - start);
		if (name.empty() || name.find('\t') != std::string::npos ||
			std::find(names.begin(), names.end(), name) != names.end()) return "malformed";
		names.push_back(name);
		if (end == std::string::npos) return nullptr;
		start = end + 1;
	}
}

inline const char *Parse(const std::string &text, Request &request)
{
	std::string fields[3];
	size_t start = 0, count = 0;
	for (;;) {
		if (count == 3) return "malformed";
		const auto end = text.find(' ', start);
		fields[count] = text.substr(start, end == std::string::npos ? end : end - start);
		if (fields[count++].empty()) return "malformed";
		if (end == std::string::npos) break;
		start = end + 1;
	}
	Request parsed;
	if (fields[0] == "panel_poll") {
		if (count != 1) return "malformed";
		request = parsed;
		return nullptr;
	}
	if (!IsVerb(fields[0])) return "unknown_command";
	if (fields[0] == "panel_agents") {
		if (count != 2) return "malformed";
		parsed.verb = Verb::Agents;
		if (const char *error = ParseNames(fields[1], parsed.names)) return error;
		request = std::move(parsed);
		return nullptr;
	}
	if (count < 2 || !LocalAgentEdit::Decimal(fields[1], parsed.id)) return "malformed";
	if (fields[0] == "panel_start") {
		if (count != 2) return "malformed";
		parsed.verb = Verb::Start;
	}
	else if (count != 3) return "malformed";
	else if (fields[0] == "panel_read") {
		parsed.verb = Verb::Read;
		if (!LocalAgentEdit::Decimal(fields[2], parsed.offset)) return "malformed";
	}
	else if (fields[0] == "panel_end") {
		parsed.verb = Verb::End;
		parsed.outcome = fields[2] == "done" ? Outcome::Done : fields[2] == "failed" ? Outcome::Failed :
			fields[2] == "cancelled" ? Outcome::Cancelled : Outcome::None;
		if (parsed.outcome == Outcome::None) return "malformed";
	}
	else {
		const bool activity = fields[0] == "panel_activity";
		parsed.verb = activity ? Verb::Activity : Verb::Text;
		if (const char *error = Decode(fields[2], activity ? MaxActivity : MaxText, !activity, parsed.text)) return error;
	}
	request = std::move(parsed);
	return nullptr;
}

class Session {
public:
	// instance tells a reopened tracker apart: every one numbers its conversations from 1.
	explicit Session(unsigned int instance) : m_instance(instance) {}
	State GetState() const { return m_state; }
	bool Cancelling() const { return m_cancel; }
	bool Connected() const { return m_ticks < ConnectedTicks; }
	const std::vector<std::string> &Agents() const { return m_agents; }
	const std::string &Agent() const { return m_agent; }	// Selected name; may not be offered yet.
	const std::string &Activity() const { return m_activity; }

	// Window side.
	bool Submit(const std::string &prompt)
	{
		if (m_state != State::Idle || prompt.size() > MaxPrompt ||
			prompt.find_first_not_of(" \t\r\n") == std::string::npos) return false;
		m_prompt = prompt;
		m_id = m_id % 65535 + 1;
		m_cancel = false;
		m_state = State::Queued;
		return true;
	}
	// Agents do not share context, so another agent starts another conversation.
	bool SelectAgent(const std::string &name)
	{
		if (m_state != State::Idle) return false;
		if (name != m_agent) {
			m_agent = name;
			m_conversation = m_conversation % 65535 + 1;
		}
		return true;
	}
	void Cancel()
	{
		if (m_state == State::Queued) Finish(Outcome::Cancelled);
		else if (m_state == State::Running) m_cancel = true;	// The helper confirms with panel_end.
	}
	void NewConversation()
	{
		// The cleared window shows nothing more from the old conversation.
		m_text.clear();
		if (m_state == State::Queued) Finish(Outcome::None);
		else if (m_state == State::Running) m_cancel = m_hidden = true;
		m_outcome = Outcome::None;
		m_conversation = m_conversation % 65535 + 1;
	}
	// Once per bridge timer event. Ticks, not wall time: a stalled UI cannot look
	// like a lost helper, since both stop together.
	void Tick()
	{
		if (m_ticks < LostTicks) ++m_ticks;
		if (m_ticks == LostTicks && m_state != State::Idle) Finish(Outcome::Lost);
	}
	std::string TakeText()
	{
		std::string text;
		text.swap(m_text);
		return text;
	}
	Outcome TakeOutcome()
	{
		const auto outcome = m_outcome;
		m_outcome = Outcome::None;
		return outcome;
	}

	// Bridge side. The reply is built before any state change.
	std::string Handle(const Request &request)
	{
		if (request.verb == Verb::Poll) {
			auto reply = Head() + ",\"state\":\"" + Name(m_state) + "\",\"id\":" + std::to_string(m_id) +
				",\"size\":" + std::to_string(m_state == State::Idle ? 0 : m_prompt.size()) +
				",\"cancel\":" + (m_cancel ? "true" : "false") +
				",\"conversation\":" + std::to_string(m_conversation) +
				",\"instance\":" + std::to_string(m_instance) + ",\"agent\":" + std::to_string(AgentIndex()) + "}";
			m_ticks = 0;
			return reply;
		}
		if (request.verb == Verb::Agents) {
			auto reply = Head() + ",\"count\":" + std::to_string(request.names.size()) + "}";
			m_agents = request.names;
			// A queued prompt was written for one agent; never hand it to another.
			if (AgentIndex() == m_agents.size()) {
				if (m_state == State::Queued) Finish(Outcome::Lost);
				if (m_state == State::Idle) SelectAgent(m_agents.front());
			}
			return reply;
		}
		// A late helper cannot write into a newer request.
		if (m_state == State::Idle || request.id != m_id) return LocalAgentEdit::Error("conflict");
		if (request.verb == Verb::Read) {
			if (request.offset >= m_prompt.size()) return LocalAgentEdit::Error("out_of_range");
			const auto chunk = m_prompt.substr(request.offset, ReadChunk);
			const auto next = request.offset + chunk.size();
			const char digits[] = "0123456789abcdef";
			std::string hex;
			hex.reserve(2 * chunk.size());
			for (const char c : chunk) {
				const auto byte = static_cast<unsigned char>(c);
				hex += digits[byte >> 4];
				hex += digits[byte & 15];
			}
			return Head() + ",\"id\":" + std::to_string(m_id) + ",\"offset\":" + std::to_string(request.offset) +
				",\"data\":\"" + hex + "\",\"next\":" + (next < m_prompt.size() ? std::to_string(next) : "null") + "}";
		}
		auto reply = Head() + ",\"id\":" + std::to_string(m_id) + "}";
		if (request.verb == Verb::Start) {
			if (m_state != State::Queued) return LocalAgentEdit::Error("conflict");
			m_state = State::Running;
			return reply;
		}
		if (m_state != State::Running) return LocalAgentEdit::Error("conflict");
		if (request.verb == Verb::Activity) {
			m_activity = request.text;
			return reply;
		}
		if (request.verb == Verb::Text) {
			if (m_text.size() + request.text.size() > MaxPending) return LocalAgentEdit::Error("too_large");
			if (!m_hidden) m_text += request.text;
			return reply;
		}
		Finish(request.outcome);
		return reply;
	}

private:
	size_t AgentIndex() const
	{
		return static_cast<size_t>(std::find(m_agents.begin(), m_agents.end(), m_agent) - m_agents.begin());
	}
	static std::string Head() { return "{\"ok\":true,\"protocol\":1"; }
	static const char *Name(State state)
	{
		return state == State::Idle ? "idle" : state == State::Queued ? "queued" : "running";
	}
	void Finish(Outcome outcome)
	{
		m_state = State::Idle;
		m_cancel = false;
		m_outcome = m_hidden ? Outcome::None : outcome;
		m_hidden = false;
		m_activity.clear();
		// The agent may have been withdrawn while it was answering.
		if (!m_agents.empty() && AgentIndex() == m_agents.size()) SelectAgent(m_agents.front());
	}

	State m_state = State::Idle;
	Outcome m_outcome = Outcome::None;
	std::string m_prompt, m_text, m_agent, m_activity;
	std::vector<std::string> m_agents;
	unsigned int m_id = 0, m_conversation = 1;
	unsigned int m_ticks = LostTicks;	// No helper seen yet.
	bool m_cancel = false;
	bool m_hidden = false;	// The running request belongs to a conversation the user left.
	const unsigned int m_instance;
};
} // namespace LocalAgentPanel
