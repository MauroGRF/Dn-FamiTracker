// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
// Deliberately built without the MFC precompiled header (Winsock include order).
#ifdef _WIN32
#include <winsock2.h>
#pragma comment(lib, "Ws2_32.lib")
#else
#include <arpa/inet.h>
#include <cerrno>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#endif
#include "LocalAgentBridge.h"
#include "LocalAgentInspection.h"
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <utility>

namespace {
#ifdef _WIN32
using Socket = SOCKET;
constexpr Socket NoSocket = INVALID_SOCKET;
void CloseSocket(Socket socket) { closesocket(socket); }
bool WouldBlock() { return WSAGetLastError() == WSAEWOULDBLOCK; }
bool Nonblocking(Socket socket) { u_long mode = 1; return ioctlsocket(socket, FIONBIO, &mode) == 0; }
constexpr int SendFlags = 0;

bool ReadEnvironment(const char *name, char *buffer, DWORD capacity, const char *&value)
{
	SetLastError(ERROR_SUCCESS);
	DWORD length = GetEnvironmentVariableA(name, buffer, capacity);
	if (length >= capacity) return false;
	value = length || GetLastError() != ERROR_ENVVAR_NOT_FOUND ? buffer : nullptr;
	return true;
}
#else
using Socket = int;
constexpr Socket NoSocket = -1;
void CloseSocket(Socket socket) { close(socket); }
bool WouldBlock() { return errno == EAGAIN || errno == EWOULDBLOCK; }
bool Nonblocking(Socket socket) { return fcntl(socket, F_SETFL, O_NONBLOCK) == 0; }
constexpr int SendFlags = MSG_NOSIGNAL;
#endif
using Clock = std::chrono::steady_clock;
constexpr size_t MaxRequest = 256;
constexpr size_t MaxReply = 2048;
// Recognition only grants a bounded transport budget, never authentication.
// The complete prefix fits below the legacy cap even with a 128-byte token.
bool BatchPrefix(const std::string &input, const char *verb = "set_cells ")
{
	const auto tab = input.find('\t');
	if (tab < 32 || tab > 128) return false;
	for (size_t i = 0; i < tab; ++i)
		if (LocalAgentEdit::Hex(input[i]) < 0) return false;
	return input.compare(tab + 1, std::strlen(verb), verb) == 0;
}

std::string Error(const char *code)
{
	return std::string("{\"ok\":false,\"error\":\"") + code + "\"}\n";
}
}

struct AgentBridge::State {
	Socket listener = NoSocket;
	Socket client = NoSocket;
	std::string token, input, output;
	AgentMediaPath mediaDirectory;
	bool allowWrite = false;
	size_t sent = 0;
	Clock::time_point deadline;
#ifdef _WIN32
	bool winsock = false;
#endif
	void CloseClient()
	{
		if (client != NoSocket) CloseSocket(client);
		client = NoSocket;
		input.clear();
		output.clear();
		sent = 0;
	}
	~State()
	{
		CloseClient();
		if (listener != NoSocket) CloseSocket(listener);
#ifdef _WIN32
		if (winsock) WSACleanup();
#endif
	}
};

AgentBridge::AgentBridge() = default;
AgentBridge::~AgentBridge() = default;

AgentBridge::StartResult AgentBridge::StartFromEnvironment()
{
	Stop();
	// Win32 reads are bounded and avoid deprecated MSVC CRT getenv (/WX).
#ifdef _WIN32
	char portBuffer[6] {}, tokenBuffer[129] {}, writeBuffer[2] {};
	const char *writeFlag = nullptr;
	const bool writeValid = ReadEnvironment("DNFT_BRIDGE_ALLOW_WRITE", writeBuffer, sizeof(writeBuffer), writeFlag);
	const char *portText = nullptr, *token = nullptr;
	if (!ReadEnvironment("DNFT_BRIDGE_PORT", portBuffer, sizeof(portBuffer), portText) ||
		!ReadEnvironment("DNFT_BRIDGE_TOKEN", tokenBuffer, sizeof(tokenBuffer), token))
		return StartResult::InvalidConfiguration;
#else
	const char *writeFlag = std::getenv("DNFT_BRIDGE_ALLOW_WRITE");
	const bool writeValid = true;
	const char *portText = std::getenv("DNFT_BRIDGE_PORT");
	const char *token = std::getenv("DNFT_BRIDGE_TOKEN");
#endif
	if (!portText && !token) return StartResult::Disabled;
	if (!portText || !token) return StartResult::InvalidConfiguration;
	size_t portLength = std::strlen(portText), tokenLength = std::strlen(token);
	if (!portLength || portLength > 5 || tokenLength < 32 || tokenLength > 128)
		return StartResult::InvalidConfiguration;
	unsigned int port = 0;
	for (size_t i = 0; i < portLength; ++i) {
		if (portText[i] < '0' || portText[i] > '9') return StartResult::InvalidConfiguration;
		port = port * 10 + portText[i] - '0';
	}
	if (port < 1024 || port > 65535) return StartResult::InvalidConfiguration;
	for (size_t i = 0; i < tokenLength; ++i)
		if (!((token[i] >= '0' && token[i] <= '9') || (token[i] >= 'a' && token[i] <= 'f')))
			return StartResult::InvalidConfiguration;

	auto next = std::make_unique<State>();
#ifdef _WIN32
	WSADATA data;
	if (WSAStartup(MAKEWORD(2, 2), &data) != 0) return StartResult::Unavailable;
	next->winsock = true;
#endif
	next->listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (next->listener == NoSocket) return StartResult::Unavailable;
#ifdef _WIN32
	BOOL exclusive = TRUE;
	if (setsockopt(next->listener, SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
		reinterpret_cast<const char *>(&exclusive), sizeof(exclusive)) != 0)
		return StartResult::Unavailable;
#endif
	sockaddr_in address {};
	address.sin_family = AF_INET;
	address.sin_port = htons(static_cast<unsigned short>(port));
	address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	if (!Nonblocking(next->listener) ||
		bind(next->listener, reinterpret_cast<sockaddr *>(&address), sizeof(address)) != 0 ||
		listen(next->listener, 1) != 0)
		return StartResult::Unavailable;
	next->token = token;
	// Startup-only capability, independent of authentication. Invalid values fail
	// closed for writes without taking away existing read-only operations.
	next->allowWrite = writeValid && writeFlag && std::strcmp(writeFlag, "1") == 0;
	// Optional render output folder; invalid or oversized values leave rendering
	// unavailable (media_unavailable) without affecting other operations.
#ifdef _WIN32
	{
		std::wstring media(LocalAgentRender::MaxMediaDirectory + 2, L'\0');
		SetLastError(ERROR_SUCCESS);
		const DWORD length = GetEnvironmentVariableW(L"DNFT_AGENT_MEDIA_DIR", &media[0], static_cast<DWORD>(media.size()));
		if (length && length < media.size()) {
			media.resize(length);
			next->mediaDirectory = LocalAgentRender::MediaDirectory(media.c_str());
		}
	}
#else
	next->mediaDirectory = LocalAgentRender::MediaDirectory(std::getenv("DNFT_AGENT_MEDIA_DIR"));
#endif
	state = std::move(next);
	return StartResult::Started;
}

void AgentBridge::Poll(const std::function<std::string()> &snapshot,
	const std::function<std::string(const LocalAgentInspection::Request &)> &inspect)
{
	if (!state) return;
	auto &s = *state;
	// Exactly one accept/receive/send per tick; never wait for network activity.
	if (s.client == NoSocket) {
		s.client = accept(s.listener, nullptr, nullptr);
		if (s.client == NoSocket) return;
		if (!Nonblocking(s.client)) { s.CloseClient(); return; }
		s.deadline = Clock::now() + std::chrono::seconds(2);
	}
	if (Clock::now() >= s.deadline) { s.CloseClient(); return; }
	if (s.output.empty()) {
		char buffer[8192];
		const size_t chunk = (BatchPrefix(s.input) || BatchPrefix(s.input,"edit_frames ") ||
			BatchPrefix(s.input,"panel_text ")) ? sizeof(buffer) : MaxRequest + 1;
		int count = recv(s.client, buffer, static_cast<int>(chunk), 0);
		if (count == 0) { s.CloseClient(); return; }
		if (count < 0) {
			if (!WouldBlock()) s.CloseClient();
			return;
		}
		try { s.input.append(buffer, static_cast<size_t>(count)); }
		catch (const std::bad_alloc &) { s.CloseClient(); return; }
		const bool frameBatch = BatchPrefix(s.input,"edit_frames ");
		const bool batch = BatchPrefix(s.input) || frameBatch;
		const auto requestLimit = frameBatch ? LocalAgentFrameBatch::RequestCap :
			batch ? LocalAgentCellBatch::RequestCap :
			BatchPrefix(s.input,"panel_text ") ? LocalAgentPanel::RequestCap : MaxRequest;
		if (s.input.size() > requestLimit) s.output = Error("too_large");
		else if (s.input.find('\n') != std::string::npos) {
			auto tab = s.input.find('\t');
			if (s.input.back() != '\n' || s.input.find('\n') != s.input.size() - 1 ||
				tab == std::string::npos || s.input.find('\t', tab + 1) != std::string::npos)
				s.output = Error("malformed");
			else {
				// Authenticate before invoking any document callback.
				unsigned int difference = static_cast<unsigned int>(tab ^ s.token.size());
				for (size_t i = 0; i < s.token.size(); ++i)
					difference |= static_cast<unsigned char>(s.token[i]) ^
						(i < tab ? static_cast<unsigned char>(s.input[i]) : 0);
				if (difference) s.output = Error("unauthorized");
				else {
					bool dispatched = false;
					try {
						auto command = s.input.substr(tab + 1, s.input.size() - tab - 2);
						if (command == "ping") s.output = "{\"ok\":true,\"protocol\":1,\"reply\":\"pong\"}\n";
						else {
						LocalAgentInspection::Request request;
						const char *error = command == "status" ? nullptr : LocalAgentInspection::Parse(command, request);
						request.edit.allowWrite = s.allowWrite;
						request.batch.allowWrite = s.allowWrite;
						request.frames.allowWrite = s.allowWrite;
						request.framePattern.allowWrite = s.allowWrite;
						request.insertion.allowWrite = s.allowWrite;
						if (error) s.output = LocalAgentInspection::Error(error);
						else if (command == "status") s.output = snapshot();
						else { dispatched = true; s.output = inspect ? inspect(request) : LocalAgentInspection::Error("not_loaded"); }
						const bool structural = !error && (request.kind == LocalAgentInspection::Kind::EditFrames || request.kind == LocalAgentInspection::Kind::FrameContext);
						const size_t replyLimit = structural ? LocalAgentFrameBatch::ReplyCap :
							!error && request.kind == LocalAgentInspection::Kind::SetCells ? LocalAgentCellBatch::ReplyCap :
							!error && request.kind == LocalAgentInspection::Kind::FrameMatrix ? 32768 : MaxReply;
						if (s.output.empty() || s.output.size() >= replyLimit ||
							s.output.find_first_of("\r\n") != std::string::npos)
							s.output = frameBatch && dispatched ? LocalAgentInspection::Error("outcome_unknown") :
								LocalAgentInspection::Error("snapshot_failed");
						s.output += '\n';
						}
					} catch (...) {
						if (!batch && !BatchPrefix(s.input,"frame_context ")) throw; // Legacy callback behavior is unchanged.
						try { s.output = Error(dispatched ? "outcome_unknown" : "allocation_failed"); }
						catch (...) { s.CloseClient(); return; } // Even an error may exhaust memory.
					}
				}
			}
		}
	}
	if (!s.output.empty()) {
		int count = send(s.client, s.output.data() + s.sent,
			static_cast<int>(s.output.size() - s.sent), SendFlags);
		if (count < 0) {
			if (!WouldBlock()) s.CloseClient();
			return;
		}
		s.sent += static_cast<size_t>(count);
		if (s.sent == s.output.size()) s.CloseClient();
	}
}

void AgentBridge::Stop() { state.reset(); }
const AgentMediaPath &AgentBridge::MediaDirectory() const
{
	static const AgentMediaPath none;
	return state ? state->mediaDirectory : none;
}
bool AgentBridge::Enabled() const { return state != nullptr; }
bool AgentBridge::AllowWrite() const { return state && state->allowWrite; }
AgentBridge &LocalAgentBridge() { static AgentBridge bridge; return bridge; }
