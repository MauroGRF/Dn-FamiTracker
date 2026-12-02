// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Action.h"
#include "LocalAgentCellBatch.h"
#include <cassert>

// Same action is compiled in the portable history fixture. MFC owns recording;
// initial Redo is inert until ownership has transferred to that one history item.
template<class Doc, class Note> class LocalAgentCellBatchAction final : public Action {
public:
    using Storage = typename Doc::CellBatchStorage;
    using Validator = const char *(*)(const LocalAgentEdit::Request &, const Doc &, const Note &);
    LocalAgentCellBatchAction(Doc &d, const LocalAgentCellBatch::Request &r,
            const LocalAgentCellBatch::Plan<Note> &p, Storage prepared, Validator v, int hint) :
        doc(d), request(r), plan(p), storage(std::move(prepared)), validate(v),
        life(d.AgentLifetime()), updateHint(hint) {
        // Normalize these private copies before recording: revalidation must not
        // copy strings or allocate a second Plan inside AddAction/Commit.
        for (auto &cell : request.cells) cell.allowWrite = request.allowWrite;
        ++life->actions;
    }
    ~LocalAgentCellBatchAction() override { --life->actions; }
    bool SaveState(const CMainFrame *) override
    {
        if (life->stale || doc.AgentLifetime() != life) return false;
        if (!request.allowWrite || request.cells.size() != plan.cells.size() ||
                !doc.GetTrackCount() || doc.GetTrackCount() > MAX_TRACKS || request.track >= doc.GetTrackCount() ||
                doc.GetChannelCount() <= 0 || static_cast<unsigned>(doc.GetChannelCount()) > MAX_CHANNELS ||
                !doc.GetPatternLength(request.track) || doc.GetPatternLength(request.track) > MAX_PATTERN_LENGTH)
            return false;
        for (std::size_t i = 0; i < plan.cells.size(); ++i) {
            Note before {}, after {};
            const auto &cell = request.cells[i];
            if (LocalAgentEdit::Prepare(cell, doc, before, after) || validate(cell, doc, after) ||
                    !(before == plan.cells[i].before) || !(after == plan.cells[i].after)) return false;
        }
        return doc.MatchesCellBatchStorage(request.track, storage);
    }
    void SaveUndoState(const CMainFrame *) override {}
    void SaveRedoState(const CMainFrame *) override {}
    void RestoreUndoState(CMainFrame *) const override {}
    void RestoreRedoState(CMainFrame *) const override {}
    bool Commit()
    {
        // A failure here is post-recording UNKNOWN, not a precommit rejection.
        if (!SaveState(nullptr)) return false;
        armed = true;
        Redo(nullptr);
        return applied;
    }
    void Undo(CMainFrame *) const override
    {
        assert(!life->stale);
        if (!applied) return; // Recorded-but-unapplied must not swap live storage.
        if (!doc.ExchangeCellBatchStorage(request.track, storage)) return;
        applied = false;
        Notify();
    }
    void Redo(CMainFrame *) const override
    {
        if (!armed || applied) return;
        assert(!life->stale);
        if (!doc.ExchangeCellBatchStorage(request.track, storage)) return;
        applied = true; // Undo is armed before any throwing bookkeeping/notification.
        storage.ReleaseBaseline();
        Notify();
    }
private:
    void Notify() const { doc.SetModifiedFlag(); doc.UpdateAllViews(nullptr, updateHint); }
    Doc &doc;
    LocalAgentCellBatch::Request request;
    LocalAgentCellBatch::Plan<Note> plan;
    mutable Storage storage;
    Validator validate;
    std::shared_ptr<LocalAgentEdit::Lifetime> life;
    int updateHint;
    bool armed = false;
    mutable bool applied = false;
};
