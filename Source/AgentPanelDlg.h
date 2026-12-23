// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include "LocalAgentPanel.h"
#include <string>
#include <vector>

// Modeless chat window for the agent panel. The session is owned by CMainFrame and
// outlives this window; both live on the UI thread.
class CAgentPanelDlg : public CDialog
{
	DECLARE_DYNAMIC(CAgentPanelDlg)

public:
	explicit CAgentPanelDlg(LocalAgentPanel::Session &session, CWnd *pParent = NULL);
	enum { IDD = IDD_AGENT_PANEL };

	void Update();	// Show received text and state; called from the bridge timer.

protected:
	virtual BOOL OnInitDialog();
	virtual void OnOK();	// Send
	virtual void OnCancel();	// Close button or Esc: hide, keep the conversation

	void Append(const std::wstring &text);
	void Layout();
	void UpdateAgents();
	void SetStatus(const CString &text);

	LocalAgentPanel::Session &m_session;
	CString m_status;
	std::vector<std::string> m_agents;	// Shown in the list
	std::string m_agent;
	bool m_answering = false;	// The name of the agent was written above its answer.

	DECLARE_MESSAGE_MAP()
	afx_msg void OnBnClickedStop();
	afx_msg void OnBnClickedNew();
	afx_msg void OnSelectAgent();
	afx_msg void OnSize(UINT nType, int cx, int cy);
	afx_msg void OnGetMinMaxInfo(MINMAXINFO *lpMMI);
};
