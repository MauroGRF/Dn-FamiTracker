// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#include "stdafx.h"
#include "LocalAgentNoteAction.h"
#include "FamiTrackerDoc.h"

LocalAgentNoteAction::LocalAgentNoteAction(CFamiTrackerDoc &d, const LocalAgentEdit::Request &r,
	const stChanNote &b, const stChanNote &a) : doc(d), request(r), before(b), after(a), life(d.AgentLifetime())
{
	++life->actions;
}
LocalAgentNoteAction::~LocalAgentNoteAction() { --life->actions; }
bool LocalAgentNoteAction::SaveState(const CMainFrame *)
{
	stChanNote current, proposed;
	return !LocalAgentEdit::Prepare(request, doc, current, proposed) && current == before && proposed == after && !(before == after);
}
void LocalAgentNoteAction::Commit()
{
	armed = true;
	Redo(nullptr);
}
void LocalAgentNoteAction::Undo(CMainFrame *) const
{
	// The frame invalidates stale history BEFORE pop and modified bookkeeping.
	ASSERT(!life->stale);
	LocalAgentEdit::Apply(doc, request, before);
	doc.UpdateAllViews(nullptr, UPDATE_PATTERN);
}
void LocalAgentNoteAction::Redo(CMainFrame *) const
{
	if (!armed) return;
	ASSERT(!life->stale);
	LocalAgentEdit::Apply(doc, request, after);
	doc.UpdateAllViews(nullptr, UPDATE_PATTERN);
}
