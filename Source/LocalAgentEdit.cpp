// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#ifdef _WIN32
#include "stdafx.h"
#include <objbase.h>
#pragma comment(lib, "Ole32.lib")
#else
#include <random>
#endif
#include "LocalAgentEdit.h"

std::string LocalAgentEdit::NewIdentity() noexcept
{
	try {
		unsigned char bytes[16] {};
#ifdef _WIN32
		GUID guid;
		if (FAILED(CoCreateGuid(&guid))) return {};
		static_assert(sizeof(guid) == sizeof(bytes), "GUID size");
		// These are identity bytes, never document/note comparison or a credential.
		const auto *raw = reinterpret_cast<const unsigned char *>(&guid);
		for (size_t i = 0; i < sizeof(bytes); ++i) bytes[i] = raw[i];
#else
		// Portable fixture identity only; Windows uses the native GUID API above.
		std::random_device random;
		for (auto &byte : bytes) byte = static_cast<unsigned char>(random());
#endif
		std::string out;
		out.reserve(32);
		for (auto byte : bytes) {
			out += "0123456789abcdef"[byte >> 4];
			out += "0123456789abcdef"[byte & 15];
		}
		return out;
	}
	catch (...) { return {}; } // Fail closed; never reuse an old identity after failure.
}
