/*
** Dn-FamiTracker - NES/Famicom sound tracker
** Copyright (C) 2020-2025 D.P.C.M.
** FamiTracker Copyright (C) 2005-2020 Jonathan Liss
** 0CC-FamiTracker Copyright (C) 2014-2018 HertzDevil
**
** This program is free software: you can redistribute it and/or modify
** it under the terms of the GNU General Public License as published by
** the Free Software Foundation, either version 3 of the License, or
** (at your option) any later version.
**
** This program is distributed in the hope that it will be useful,
** but WITHOUT ANY WARRANTY; without even the implied warranty of
** MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
** GNU General Public License for more details.
**
** You should have received a copy of the GNU General Public License
** along with this program. If not, see https://www.gnu.org/licenses/.
*/

#pragma once


#include "PatternNote.h"		// // //
#include "PatternBatchStorage.h"
#include "FrameBatchStorage.h"

// // // Highlight settings
struct stHighlight {
	int First;
	int Second;
	int Offset = 0;

	constexpr bool operator==(const stHighlight& other) const noexcept {
		return First == other.First && Second == other.Second && Offset == other.Offset;
	}

	constexpr bool operator!=(const stHighlight& other) const noexcept {
		return !(*this == other);
	}
};

// // // moved from FamiTrackerDoc.h
const unsigned int DEFAULT_TEMPO_NTSC = 150;
const unsigned int DEFAULT_TEMPO_PAL  = 125;
const unsigned int DEFAULT_SPEED      = 6;

// TODO rename to CTrack perhaps?

// CPatternData holds all notes in the patterns
class CPatternData
{
public:
	CPatternData(unsigned int PatternLength = DEFAULT_ROW_COUNT);		// // //
	~CPatternData();

	bool IsCellFree(unsigned int Channel, unsigned int Pattern, unsigned int Row) const;
	bool IsPatternEmpty(unsigned int Channel, unsigned int Pattern) const;
	bool IsPatternInUse(unsigned int Channel, unsigned int Pattern) const;

	void ClearEverything();
	void ClearPattern(unsigned int Channel, unsigned int Pattern);

	stChanNote *GetPatternData(unsigned int Channel, unsigned int Pattern, unsigned int Row);
	bool ReadPatternNote(unsigned int Channel, unsigned int Pattern, unsigned int Row, stChanNote *Note) const;

	using CellBatchStorage = PatternBatchStorage<stChanNote, MAX_PATTERN_LENGTH>;
	CellBatchStorage PrepareCellBatchStorage(const std::vector<CellBatchStorage::Cell> &cells) const {
		return CellBatchStorage::Prepare(m_pPatternData, cells);
	}
	bool MatchesCellBatchStorage(const CellBatchStorage &batch) const {
		return batch.Matches(m_pPatternData);
	}
	bool ExchangeCellBatchStorage(CellBatchStorage &batch) noexcept {
		return batch.Exchange(m_pPatternData);
	}

	// Raw structural seams: do not transform bookmarks, allocate notes or set flags.
	void CaptureFrameTable(FrameBatch::State &state) const noexcept {
		state.frames = m_iFrameCount;
		for (unsigned f=0; f<MAX_FRAMES; ++f)
			for (unsigned c=0; c<MAX_CHANNELS; ++c) state.physical[f][c]=m_iFrameList[f][c];
	}
	bool MatchesFrameTable(const FrameBatch::State &state) const noexcept {
		if (state.frames!=m_iFrameCount) return false;
		for (unsigned f=0; f<MAX_FRAMES; ++f)
			for (unsigned c=0; c<MAX_CHANNELS; ++c)
				if (state.physical[f][c]!=m_iFrameList[f][c]) return false;
		return true;
	}
	void ExchangeFrameTable(FrameBatch::Table &table, unsigned &frames) noexcept {
		for (unsigned f=0; f<MAX_FRAMES; ++f)
			for (unsigned c=0; c<MAX_CHANNELS; ++c) std::swap(table[f][c],m_iFrameList[f][c]);
		std::swap(frames,m_iFrameCount);
	}

	CString GetTitle() const;
	unsigned int GetPatternLength() const;
	unsigned int GetFrameCount() const;
	unsigned int GetSongSpeed() const;
	unsigned int GetSongTempo() const;
	int GetEffectColumnCount(int Channel) const;;
	bool GetSongGroove() const;		// // //

	void SetTitle(CString str);
	void SetPatternLength(unsigned int Length);
	void SetFrameCount(unsigned int Count);
	void SetSongSpeed(unsigned int Speed);
	void SetSongTempo(unsigned int Tempo);
	void SetEffectColumnCount(int Channel, int Count);;
	void SetSongGroove(bool Groove);		// // //

	unsigned int GetFramePattern(unsigned int Frame, unsigned int Channel) const;
	void SetFramePattern(unsigned int Frame, unsigned int Channel, unsigned int Pattern);

	void SetHighlight(const stHighlight Hl);		// // //
	stHighlight GetRowHighlight() const;

	void SwapChannels(unsigned int First, unsigned int Second);		// // //

private:
	stChanNote *GetPatternData(unsigned int Channel, unsigned int Pattern, unsigned int Row) const;
	void AllocatePattern(unsigned int Channel, unsigned int Patterns);

public:
	// // // moved from CFamiTrackerDoc
	static const CString DEFAULT_TITLE;
	static const stHighlight DEFAULT_HIGHLIGHT;

private:
	static const unsigned DEFAULT_ROW_COUNT;

	// Track parameters
	CString      m_sTrackName;				// // // moved
	unsigned int m_iPatternLength;			// Amount of rows in one pattern
	unsigned int m_iFrameCount;				// Number of frames
	unsigned int m_iSongSpeed;				// Song speed
	unsigned int m_iSongTempo;				// Song tempo
	bool		 m_bUseGroove;				// // // Groove

	// Row highlight settings
	stHighlight  m_vRowHighlight;			// // //

	// Number of visible effect columns for each channel
	unsigned char m_iEffectColumns[MAX_CHANNELS];

	// List of the patterns assigned to frames
	unsigned char m_iFrameList[MAX_FRAMES][MAX_CHANNELS];		

	// Ordinary accesses use GetPatternData(); detached cell batches exchange
	// complete arrays through the bounded transaction above, under the doc lock.
	stChanNote *m_pPatternData[MAX_CHANNELS][MAX_PATTERN];
};
