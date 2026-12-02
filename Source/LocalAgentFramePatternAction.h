// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Action.h"
#include "LocalAgentFramePattern.h"
#include <cassert>

// The exact action is also instantiated against a synthetic document in portable
// tests. No selected track/cursor/clipboard state; no merge. Ownership is recorded
// with initial Redo disarmed before Commit can touch the scalar reference.
template<class Doc> class LocalAgentFramePatternAction final : public Action {
public:
	LocalAgentFramePatternAction(Doc &d, const LocalAgentFramePattern::Request &r,
		unsigned int b, int hint) : doc(d), request(r), before(b),
		life(d.AgentLifetime()), updateHint(hint) { ++life->actions; }
	~LocalAgentFramePatternAction() override { --life->actions; }
	bool SaveState(const CMainFrame *) override
	{
		unsigned int current = 0;
		return !LocalAgentFramePattern::Prepare(request, doc, current) &&
			current == before && before != request.pattern;
	}
	void SaveUndoState(const CMainFrame *) override {}
	void SaveRedoState(const CMainFrame *) override {}
	void RestoreUndoState(CMainFrame *) const override {}
	void RestoreRedoState(CMainFrame *) const override {}
	void Commit() { armed = true; Redo(nullptr); }
	void Undo(CMainFrame *) const override { Apply(before); }
	void Redo(CMainFrame *) const override { if (armed) Apply(request.pattern); }
private:
	void Apply(unsigned int pattern) const
	{
		// Native history invalidation happens BEFORE pop and modified bookkeeping.
		assert(!life->stale);
		LocalAgentFramePattern::Apply(doc, request, pattern);
		doc.UpdateAllViews(nullptr, updateHint);
	}
	Doc &doc;
	LocalAgentFramePattern::Request request;
	unsigned int before;
	std::shared_ptr<LocalAgentEdit::Lifetime> life;
	int updateHint;
	bool armed = false;
};
