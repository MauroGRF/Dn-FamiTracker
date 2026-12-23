// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#include "stdafx.h"
#include "resource.h"
#include "AgentPanelDlg.h"
#include "LocalAgentBridge.h"
#include "str_conv/str_conv.hpp"

using LocalAgentPanel::Outcome;
using LocalAgentPanel::State;

namespace {
constexpr int MAX_TRANSCRIPT = 400000;	// Characters kept in the window
}

IMPLEMENT_DYNAMIC(CAgentPanelDlg, CDialog)

CAgentPanelDlg::CAgentPanelDlg(LocalAgentPanel::Session &session, CWnd *pParent /*=NULL*/)
	: CDialog(CAgentPanelDlg::IDD, pParent), m_session(session)
{
}

BEGIN_MESSAGE_MAP(CAgentPanelDlg, CDialog)
	ON_BN_CLICKED(IDC_AGENT_STOP, OnBnClickedStop)
	ON_BN_CLICKED(IDC_AGENT_NEW, OnBnClickedNew)
END_MESSAGE_MAP()

BOOL CAgentPanelDlg::OnInitDialog()
{
	CDialog::OnInitDialog();
	SendDlgItemMessage(IDC_AGENT_TRANSCRIPT, EM_SETLIMITTEXT, 0, 0);	// Maximum
	SendDlgItemMessage(IDC_AGENT_PROMPT, EM_SETLIMITTEXT, LocalAgentPanel::MaxPrompt, 0);
	Update();
	GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
	return FALSE;	// Focus was set explicitly.
}

void CAgentPanelDlg::Append(const std::wstring &text)
{
	std::wstring lines;
	lines.reserve(text.size());
	for (const wchar_t c : text) {
		if (c == L'\r') continue;
		if (c == L'\n') lines += L'\r';
		lines += c;
	}
	HWND hEdit = GetDlgItem(IDC_AGENT_TRANSCRIPT)->GetSafeHwnd();
	int length = ::GetWindowTextLengthW(hEdit);
	if (length > MAX_TRANSCRIPT) {
		::SendMessageW(hEdit, EM_SETSEL, 0, length / 2);
		::SendMessageW(hEdit, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(L""));
		length = ::GetWindowTextLengthW(hEdit);
	}
	::SendMessageW(hEdit, EM_SETSEL, length, length);
	::SendMessageW(hEdit, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(lines.c_str()));
}

void CAgentPanelDlg::SetStatus(const CString &text)
{
	if (text == m_status) return;	// Runs 20 times per second; avoid flicker.
	m_status = text;
	SetDlgItemText(IDC_AGENT_STATUS, text);
}

void CAgentPanelDlg::Update()
{
	const std::string text = m_session.TakeText();
	if (!text.empty()) Append(conv::to_wide(text));
	switch (m_session.TakeOutcome()) {
	case Outcome::Done: Append(L"\n"); break;
	case Outcome::Failed: Append(L"(The request failed.)\n\n"); break;
	case Outcome::Cancelled: Append(L"(Stopped. Edits already made can be undone.)\n\n"); break;
	case Outcome::Lost: Append(L"(The agent helper stopped responding.)\n\n"); break;
	case Outcome::None: break;
	}

	const State state = m_session.GetState();
	const bool connected = m_session.Connected();
	const CString access = LocalAgentBridge().AllowWrite() ? _T("Editing enabled") : _T("Read-only");
	if (!LocalAgentBridge().Enabled())
		SetStatus(_T("Agent bridge disabled. Open the tracker with the agent launcher."));
	else if (state == State::Running)
		SetStatus((m_session.Cancelling() ? _T("Stopping... - ") : _T("Working... - ")) + access);
	else if (!connected)
		SetStatus(_T("Agent helper not connected. Run tools/dnft_agent_panel.py."));
	else
		SetStatus((state == State::Queued ? _T("Sending... - ") : _T("Ready - ")) + access);

	const auto enable = [this](int id, bool enabled) {
		CWnd *pWnd = GetDlgItem(id);
		if ((pWnd->IsWindowEnabled() != FALSE) == enabled) return;
		// A disabled control must not keep the keyboard focus.
		if (!enabled && ::GetFocus() == pWnd->GetSafeHwnd()) GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
		pWnd->EnableWindow(enabled);
	};
	enable(IDOK, state == State::Idle && connected);
	enable(IDC_AGENT_STOP, state != State::Idle && !m_session.Cancelling());
}

void CAgentPanelDlg::OnOK()
{
	if (m_session.GetState() != State::Idle || !m_session.Connected()) return;
	HWND hEdit = GetDlgItem(IDC_AGENT_PROMPT)->GetSafeHwnd();
	std::wstring prompt(::GetWindowTextLengthW(hEdit) + 1, L'\0');
	prompt.resize(::GetWindowTextW(hEdit, &prompt[0], static_cast<int>(prompt.size())));
	const std::string bytes = conv::to_utf8(prompt);
	if (bytes.size() > LocalAgentPanel::MaxPrompt) {
		Append(L"(The message is too long.)\n\n");
		return;
	}
	if (!m_session.Submit(bytes)) return;	// Blank
	Append(L"> " + prompt + L"\n\n");
	::SetWindowTextW(hEdit, L"");
	GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
	Update();
}

void CAgentPanelDlg::OnCancel()
{
	ShowWindow(SW_HIDE);
}

void CAgentPanelDlg::OnBnClickedStop()
{
	m_session.Cancel();
	Update();
	GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
}

void CAgentPanelDlg::OnBnClickedNew()
{
	m_session.NewConversation();
	Update();
	::SetWindowTextW(GetDlgItem(IDC_AGENT_TRANSCRIPT)->GetSafeHwnd(), L"");
	GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
}
