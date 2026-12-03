// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "Action.h"
#include "LocalAgentFrameBatch.h"

// Native and portable fixture compile this same deferred-ownership action.
template<class Doc> class LocalAgentFrameBatchAction final : public Action {
public:
    using Storage=typename Doc::FrameBatchStorage;
    using Safety=void (*)(CMainFrame *,unsigned,unsigned);
    LocalAgentFrameBatchAction(Doc &d,const LocalAgentFrameBatch::Request &r,
            const LocalAgentFrameBatch::Plan &p,Storage s,int hint,Safety safe=nullptr):
        doc(d),track(r.track),channels(p.channels),tracks(p.tracks),length(p.length),
        identity(r.identity),storage(std::move(s)),afterBookmarks(p.after.bookmarks),
        life(d.AgentLifetime()),updateHint(hint),safety(safe) { ++life->actions; }
    ~LocalAgentFrameBatchAction() override { --life->actions; } // Never dereference doc here.
    bool SaveState(const CMainFrame *) override {
        return !life->stale && doc.AgentLifetime()==life && life->identity==identity &&
            doc.GetTrackCount()==tracks && track<tracks &&
            static_cast<unsigned>(doc.GetChannelCount())==channels && doc.GetPatternLength(track)==length &&
            doc.MatchesFrameBatchState(track,storage.baseline);
    }
    // GUI bookmark edits are not history actions. Never exchange their newer
    // contents for an old snapshot, and never discard either history stack.
    bool CanUndo() const override {
        return !Live() || !applied || doc.MatchesFrameBatchBookmarks(track,afterBookmarks);
    }
    bool CanRedo() const override {
        return !Live() || !armed || applied ||
            doc.MatchesFrameBatchBookmarks(track,storage.baseline.bookmarks);
    }
    void SaveUndoState(const CMainFrame *) override {}
    void SaveRedoState(const CMainFrame *) override {}
    void RestoreUndoState(CMainFrame *) const override {}
    void RestoreRedoState(CMainFrame *) const override {}
    bool Commit(CMainFrame *frame=nullptr) {
        if (!SaveState(nullptr)) return false;
        armed=true; Redo(frame); return applied;
    }
    void Undo(CMainFrame *frame) const override {
        if (!Live() || !applied || !CanUndo()) return;
        if (!doc.ExchangeFrameBatchStorage(track,storage)) return;
        applied=false;
        Notify(frame);
    }
    void Redo(CMainFrame *frame) const override {
        if (!armed || applied || !Live() || !CanRedo()) return;
        if (!doc.ExchangeFrameBatchStorage(track,storage)) return;
        applied=true; // Always arm Undo BEFORE notification can throw.
        Notify(frame);
    }
private:
    bool Live() const { return !life->stale && doc.AgentLifetime()==life; }
    void Notify(CMainFrame *frame) const {
        // Clamp before views see the smaller count, including on Undo insertion.
        if (safety && doc.GetFrameCount(track)<storage.frames)
            safety(frame,track,doc.GetFrameCount(track));
        doc.SetModifiedFlag(); doc.UpdateAllViews(nullptr,updateHint);
    }
    Doc &doc;
    unsigned track,channels,tracks,length;
    std::string identity;
    mutable Storage storage;
    const std::vector<FrameBatch::Bookmark> afterBookmarks;
    std::shared_ptr<LocalAgentEdit::Lifetime> life;
    int updateHint;
    Safety safety;
    bool armed=false;
    mutable bool applied=false;
};
