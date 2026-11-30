// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "LocalAgentInspection.h"

namespace LocalAgentInspection {
struct MacroData {
	bool enabled;
	int index; // -1: FDS instrument-local sequence, not a shared pool index
	unsigned int count, loop, release, setting;
	bool present;
};
struct DpcmData {
	unsigned int sample, pitch;
	bool loop;
	unsigned int offset, delta;
};
inline bool IsInstrumentRequest(Kind kind)
{
	return kind == Kind::Instruments || kind == Kind::Macro || kind == Kind::Dpcm ||
		kind == Kind::Patch || kind == Kind::Wave || kind == Kind::Modulation;
}
inline const char *Boolean(bool value) { return value ? "true" : "false"; }
// Escape UTF-16 code units, including surrogate pairs, into ASCII JSON.
inline std::string QuoteName(const std::u16string &name)
{
	static const char hex[] = "0123456789abcdef";
	std::string out = "\"";
	for (auto c : name) {
		if (c >= 32 && c < 127 && c != '"' && c != '\\') out += static_cast<char>(c);
		else {
			out += "\\u";
			for (int shift = 12; shift >= 0; shift -= 4) out += hex[(c >> shift) & 15];
		}
	}
	return out + '"';
}
// Provider owns a const instrument reference while caller holds the document lock.
// Metadata reads validate bounds before item access. No editing/export getter is used.
template<class Provider>
std::string InstrumentSnapshot(const Request &r, Provider &p)
{
	if (!IsInstrumentRequest(r.kind)) return Error("snapshot_failed");
	if (r.kind == Kind::Instruments) {
		if (r.start >= 64) return Error("out_of_range");
		std::string entries;
		unsigned int end = 64;
		for (auto slot = r.start; slot < 64; ++slot) {
			auto error = p.Load(slot);
			if (error) {
				if (std::string(error) == "missing_instrument") continue;
				return Error(error);
			}
			auto name = p.Name();
			if (name.size() > 127) return Error("snapshot_failed");
			entries = "{\"slot\":" + Number(slot) + ",\"type\":" + Number(p.Type()) +
				",\"name\":" + QuoteName(name) + "}";
			end = slot + 1;
			break; // one complete name per page; never truncate
		}
		return "{\"ok\":true,\"protocol\":1" + Page(r.start, end, 64) +
			",\"instruments\":[" + entries + "]}";
	}
	if (r.slot >= 64) return Error("out_of_range");
	if (auto error = p.Load(r.slot)) return Error(error);
	const auto type = p.Type();
	std::string out = "{\"ok\":true,\"protocol\":1,\"slot\":" + Number(r.slot) +
		",\"type\":" + Number(type);
	unsigned int count = 0, pageSize = 16;
	if (r.kind == Kind::Macro) {
		if (type == 3 || type < 1 || type > 6) return Error("inapplicable");
		if (r.selector >= (type == 4 ? 3U : 5U)) return Error("out_of_range");
		auto m = p.Macro(r.selector);
		count = m.count;
		if (count > MAX_SEQUENCE_ITEMS) return Error("snapshot_failed");
		if (r.start >= count && !(r.start == 0 && count == 0)) return Error("out_of_range");
		out += ",\"sequence_type\":" + Number(r.selector) + ",\"enabled\":" + Boolean(m.enabled) +
			",\"index\":" + (m.index < 0 ? "null" : Number(m.index)) +
			",\"present\":" + Boolean(m.present) + ",\"count\":" + Number(count) +
			",\"loop\":" + Number(m.loop) + ",\"release\":" + Number(m.release) +
			",\"setting\":" + Number(m.setting);
	}
	else if (r.kind == Kind::Dpcm) {
		if (type != 1) return Error("inapplicable");
		count = OCTAVE_RANGE * NOTE_RANGE;
		pageSize = 8;
		out += ",\"count\":" + Number(count);
	}
	else if (r.kind == Kind::Patch) {
		if (type != 3) return Error("inapplicable");
		out += ",\"patch\":" + Number(p.Patch()) + ",\"registers\":[";
		for (unsigned int i = 0; i < 8; ++i) {
			if (i) out += ',';
			out += Number(p.Register(i));
		}
		return out + "]}";
	}
	else if (r.kind == Kind::Wave) {
		if (type != 4 && type != 5) return Error("inapplicable");
		count = p.WaveSize();
		auto waves = type == 4 ? 1U : p.WaveCount();
		if (!count || count > (type == 4 ? 64U : 240U) || !waves || waves > 64)
			return Error("snapshot_failed");
		if (r.selector >= waves) return Error("out_of_range");
		out += ",\"wave\":" + Number(r.selector) + ",\"wave_size\":" + Number(count) +
			",\"wave_count\":" + Number(waves);
		if (type == 5) out += ",\"wave_position\":" + Number(p.WavePosition());
	}
	else if (r.kind == Kind::Modulation) {
		if (type != 4) return Error("inapplicable");
		count = 32;
		// Validate start before settings/payload access as for every other page.
		if (r.start >= count) return Error("out_of_range");
		out += std::string(",\"enabled\":") + Boolean(p.ModEnabled()) +
			",\"speed\":" + Number(p.ModSpeed()) + ",\"depth\":" + Number(p.ModDepth()) +
			",\"delay\":" + Number(p.ModDelay()) + ",\"count\":" + Number(count);
	}
	if (r.start >= count && !(r.kind == Kind::Macro && !count && !r.start)) return Error("out_of_range");
	auto end = (std::min)(r.start + pageSize, count);
	out += Page(r.start, end, count) + (r.kind == Kind::Dpcm ? ",\"keys\":[" : ",\"items\":[");
	for (auto i = r.start; i < end; ++i) {
		if (i != r.start) out += ',';
		if (r.kind == Kind::Macro) out += std::to_string(p.SequenceItem(r.selector, i));
		else if (r.kind == Kind::Wave) out += Number(p.WaveItem(r.selector, i));
		else if (r.kind == Kind::Modulation) out += Number(p.ModItem(i));
		else {
			auto d = p.Dpcm(i);
			out += "{\"key\":" + Number(i) + ",\"sample_index\":" + Number(d.sample) +
				",\"sample_slot\":" + (d.sample ? Number(d.sample - 1) : "null") +
				",\"pitch\":" + Number(d.pitch) + ",\"loop\":" + Boolean(d.loop) +
				",\"loop_offset\":" + Number(d.offset) + ",\"delta\":" + Number(d.delta) + "}";
		}
	}
	return out + "]}";
}
} // namespace LocalAgentInspection

#ifdef _WIN32
#include "Instrument.h"
#include "SeqInstrument.h"
#include "Instrument2A03.h"
#include "InstrumentFDS.h"
#include "InstrumentN163.h"
#include "InstrumentVRC7.h"
#include "InstrumentManager.h"
#include "Sequence.h"
#include "SequenceManager.h"
#include "SequenceCollection.h"
namespace LocalAgentInspection {
// UI-thread only, under LockDocument(0). Instrument lock is also try-only.
class NativeInstrumentProvider {
public:
	explicit NativeInstrumentProvider(const CInstrumentManager &manager) : manager(manager) {}
	const char *Load(unsigned int slot) {
		if (!manager.TryReadInstrument(slot, instrument)) return "busy";
		return instrument ? nullptr : "missing_instrument";
	}
	unsigned int Type() const { return instrument->GetType(); }
	std::u16string Name() const {
		const auto name = instrument->GetName();
		int length = 0;
		while (length < CInstrument::INST_NAME_MAX && name[length]) ++length;
		if (length == CInstrument::INST_NAME_MAX) return std::u16string(128, u'?');
		if (!length) return {};
		wchar_t wide[CInstrument::INST_NAME_MAX] {};
		// Native names are ANSI (the same CP_ACP conversion used by CString).
		int size = MultiByteToWideChar(CP_ACP, MB_ERR_INVALID_CHARS, name, length,
			wide, CInstrument::INST_NAME_MAX);
		if (!size) return std::u16string(128, u'?'); // explicit snapshot_failed, not loss/truncation
		return std::u16string(wide, wide + size);
	}
	MacroData Macro(unsigned int type) const {
		auto seqInst = static_cast<const CSeqInstrument *>(instrument.get());
		const auto index = Type() == INST_FDS ? -1 : seqInst->GetSeqIndex(type);
		const CSequence *seq = nullptr;
		if (Type() == INST_FDS) seq = static_cast<const CInstrumentFDS *>(instrument.get())->GetSequence(type);
		else if (index >= 0 && index < CSequenceCollection::MAX_SEQUENCES) {
			const CSequenceManager *sm = manager.GetSequenceManager(Type());
			const CSequenceCollection *col = sm ? sm->GetCollection(type) : nullptr;
			if (col) seq = col->GetSequence(index); // const overload: never creates storage
		}
		sequence = seq;
		return {seqInst->GetSeqEnable(type) != 0, index, seq ? seq->GetItemCount() : 0,
			seq ? seq->GetLoopPoint() : ~0U, seq ? seq->GetReleasePoint() : ~0U,
			seq ? seq->GetSetting() : 0, seq != nullptr};
	}
	int SequenceItem(unsigned int, unsigned int i) const { return sequence->GetItem(i); }
	DpcmData Dpcm(unsigned int key) const {
		auto inst = static_cast<const CInstrument2A03 *>(instrument.get());
		const auto octave = key / NOTE_RANGE, note = key % NOTE_RANGE;
		return {static_cast<unsigned char>(inst->GetSampleIndex(octave, note)),
			static_cast<unsigned char>(inst->GetSamplePitch(octave, note)), inst->GetSampleLoop(octave, note),
			static_cast<unsigned char>(inst->GetSampleLoopOffset(octave, note)),
			static_cast<unsigned char>(inst->GetSampleDeltaValue(octave, note))};
	}
	unsigned int Patch() const { return Vrc7()->GetPatch(); }
	unsigned int Register(unsigned int i) const { return Vrc7()->GetCustomReg(i); }
	unsigned int WaveSize() const { return Type() == INST_FDS ? 64 : N163()->GetWaveSize(); }
	unsigned int WaveCount() const { return N163()->GetWaveCount(); }
	unsigned int WavePosition() const { return N163()->GetWavePos(); }
	unsigned int WaveItem(unsigned int wave, unsigned int i) const {
		return Type() == INST_FDS ? Fds()->GetSample(i) : N163()->GetSample(wave, i);
	}
	unsigned int ModItem(unsigned int i) const { return Fds()->GetModulation(i); }
	unsigned int ModSpeed() const { return Fds()->GetModulationSpeed(); }
	unsigned int ModDepth() const { return Fds()->GetModulationDepth(); }
	unsigned int ModDelay() const { return Fds()->GetModulationDelay(); }
	bool ModEnabled() const { return Fds()->GetModulationEnable(); }
private:
	const CInstrumentFDS *Fds() const { return static_cast<const CInstrumentFDS *>(instrument.get()); }
	const CInstrumentN163 *N163() const { return static_cast<const CInstrumentN163 *>(instrument.get()); }
	const CInstrumentVRC7 *Vrc7() const { return static_cast<const CInstrumentVRC7 *>(instrument.get()); }
	const CInstrumentManager &manager;
	std::shared_ptr<const CInstrument> instrument;
	mutable const CSequence *sequence = nullptr;
};
} // namespace LocalAgentInspection
#endif
