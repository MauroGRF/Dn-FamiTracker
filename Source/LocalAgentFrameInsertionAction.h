// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Action.h"
#include "LocalAgentFrameInsertion.h"
#include <cassert>

// Same production action is instantiated by portable tests. Native AddFrames /
// RemoveFrame shift all available reference columns and bookmarks, not notes.
template<class Doc> class LocalAgentFrameInsertionAction final : public Action {
public:
	LocalAgentFrameInsertionAction(Doc &d, const LocalAgentFrameInsertion::Request &r,
		const LocalAgentFrameInsertion::Plan &p, int hint) : doc(d), request(r), plan(p),
		life(d.AgentLifetime()), updateHint(hint) { ++life->actions; }
	~LocalAgentFrameInsertionAction() override { --life->actions; }
	bool SaveState(const CMainFrame *) override
	{
		LocalAgentFrameInsertion::Plan current;
		return !LocalAgentFrameInsertion::Prepare(request, doc, current) && current == plan;
	}
	void SaveUndoState(const CMainFrame *) override {}
	void SaveRedoState(const CMainFrame *) override {}
	void RestoreUndoState(CMainFrame *) const override {}
	void RestoreRedoState(CMainFrame *) const override {}
	bool Live() const { return !life->stale; }
	bool Commit() { armed = true; Redo(nullptr); return inserted; }
	void Undo(CMainFrame *) const override
	{
		assert(Live());
		// A recorded-but-never-committed action must NOT remove an existing row.
		if (!inserted) return;
		if (!doc.RemoveFrame(request.track, request.frame+1)) return;
		inserted = false;
		Notify();
	}
	void Redo(CMainFrame *) const override
	{
		if (!armed) return;
		assert(Live());
		if (!doc.AddFrames(request.track, request.frame+1, 1)) return;
		inserted = true; // Undo is safe if a later setter/notification fails.
		for (unsigned int c = 0; c < plan.channels; ++c)
			doc.SetPatternAtFrame(request.track, request.frame+1, c, plan.patterns[c]);
		Notify();
	}
private:
	void Notify() const { doc.SetModifiedFlag(); doc.UpdateAllViews(nullptr, updateHint); }
	Doc &doc;
	LocalAgentFrameInsertion::Request request;
	LocalAgentFrameInsertion::Plan plan;
	std::shared_ptr<LocalAgentEdit::Lifetime> life;
	int updateHint;
	bool armed = false;
	mutable bool inserted = false;
};
