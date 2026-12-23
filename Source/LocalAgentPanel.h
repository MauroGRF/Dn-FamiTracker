// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentEdit.h"
#include <string>

// Prompt panel state, UI thread only. The panel queues one prompt; an external helper
// polls for it over the bridge, runs the agent and sends text back. The tracker never
// starts a process, contacts a provider or stores the conversation.
namespace LocalAgentPanel {
constexpr size_t MaxPrompt = 4000;	// UTF-8 bytes
constexpr size_t MaxText = 4096;	// UTF-8 bytes in one panel_text
constexpr size_t MaxPending = 1 << 20;	// Received text the window has not shown yet
constexpr size_t ReadChunk = 800;	// Prompt bytes in one panel_read reply
constexpr size_t RequestCap = 16384;	// Credential, tab and terminal LF included
constexpr unsigned int ConnectedTicks = 60;	// 3 s of the 50 ms bridge timer
constexpr unsigned int LostTicks = 300;	// 15 s

enum class Verb { Poll, Read, Start, Text, End };
enum class State { Idle, Queued, Running };
enum class Outcome { None, Done, Failed, Cancelled, Lost };

struct Request {
	Verb verb = Verb::Poll;
	unsigned int id = 0, offset = 0;
	std::string text;
	Outcome outcome = Outcome::None;
};

inline bool IsVerb(const std::string &verb)
{
	return verb == "panel_poll" || verb == "panel_read" || verb == "panel_start" ||
		verb == "panel_text" || verb == "panel_end";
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
		parsed.verb = Verb::Text;
		const auto &hex = fields[2];
		if (hex.size() % 2) return "malformed";
		if (hex.size() > 2 * MaxText) return "too_large";
		parsed.text.reserve(hex.size() / 2);
		for (size_t i = 0; i < hex.size(); i += 2) {
			const int high = LocalAgentEdit::Hex(hex[i]), low = LocalAgentEdit::Hex(hex[i + 1]);
			if (high < 0 || low < 0) return "malformed";
			const auto byte = static_cast<unsigned char>(high * 16 + low);
			// Plain text for a window: no control bytes except tab and line feed.
			if ((byte < 32 && byte != '\t' && byte != '\n') || byte == 127) return "malformed";
			parsed.text += static_cast<char>(byte);
		}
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
				",\"instance\":" + std::to_string(m_instance) + "}";
			m_ticks = 0;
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
		if (request.verb == Verb::Text) {
			if (m_text.size() + request.text.size() > MaxPending) return LocalAgentEdit::Error("too_large");
			if (!m_hidden) m_text += request.text;
			return reply;
		}
		Finish(request.outcome);
		return reply;
	}

private:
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
	}

	State m_state = State::Idle;
	Outcome m_outcome = Outcome::None;
	std::string m_prompt, m_text;
	unsigned int m_id = 0, m_conversation = 1;
	unsigned int m_ticks = LostTicks;	// No helper seen yet.
	bool m_cancel = false;
	bool m_hidden = false;	// The running request belongs to a conversation the user left.
	const unsigned int m_instance;
};
} // namespace LocalAgentPanel
