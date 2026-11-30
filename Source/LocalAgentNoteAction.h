// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Action.h"
#include "LocalAgentEdit.h"
#include "PatternNote.h"
class CFamiTrackerDoc;

// No selection/frame state and no callbacks in destruction. Initial Redo is deliberately
// deferred until AddAction has recorded ownership, so post-apply failures remain undoable.
class LocalAgentNoteAction final : public Action {
public:
	LocalAgentNoteAction(CFamiTrackerDoc &doc, const LocalAgentEdit::Request &request,
		const stChanNote &before, const stChanNote &after);
	~LocalAgentNoteAction() override;
	bool SaveState(const CMainFrame *) override;
	void Undo(CMainFrame *) const override;
	void Redo(CMainFrame *) const override;
	void SaveUndoState(const CMainFrame *) override {}
	void SaveRedoState(const CMainFrame *) override {}
	void RestoreUndoState(CMainFrame *) const override {}
	void RestoreRedoState(CMainFrame *) const override {}
	void Commit();
private:
	CFamiTrackerDoc &doc;
	LocalAgentEdit::Request request;
	stChanNote before, after;
	std::shared_ptr<LocalAgentEdit::Lifetime> life;
	bool armed = false;
};
