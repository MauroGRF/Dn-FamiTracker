// Dn-FamiTracker - Copyright (C) 2026 D.P.C.M.
// SPDX-License-Identifier: GPL-3.0-or-later
#include "stdafx.h"
#include "resource.h"
#include "AgentPanelDlg.h"
#include "LocalAgentBridge.h"
#include "str_conv/str_conv.hpp"
#include <algorithm>

using LocalAgentPanel::Outcome;
using LocalAgentPanel::State;

namespace {
constexpr int MAX_TRANSCRIPT = 400000;	// Characters kept in the window
const TCHAR SETTINGS_SECTION[] = _T("Agent panel");
const TCHAR SETTINGS_AGENT[] = _T("Agent");
}

IMPLEMENT_DYNAMIC(CAgentPanelDlg, CDialog)

CAgentPanelDlg::CAgentPanelDlg(LocalAgentPanel::Session &session, CWnd *pParent /*=NULL*/)
	: CDialog(CAgentPanelDlg::IDD, pParent), m_session(session)
{
}

BEGIN_MESSAGE_MAP(CAgentPanelDlg, CDialog)
	ON_BN_CLICKED(IDC_AGENT_STOP, OnBnClickedStop)
	ON_BN_CLICKED(IDC_AGENT_NEW, OnBnClickedNew)
	ON_CBN_SELCHANGE(IDC_AGENT_NAME, OnSelectAgent)
	ON_WM_SIZE()
	ON_WM_GETMINMAXINFO()
END_MESSAGE_MAP()

BOOL CAgentPanelDlg::OnInitDialog()
{
	CDialog::OnInitDialog();
	SendDlgItemMessage(IDC_AGENT_TRANSCRIPT, EM_SETLIMITTEXT, 0, 0);	// Maximum
	SendDlgItemMessage(IDC_AGENT_PROMPT, EM_SETLIMITTEXT, LocalAgentPanel::MaxPrompt, 0);
	// Remembered across launches; used once a helper offers it.
	const CString agent = AfxGetApp()->GetProfileString(SETTINGS_SECTION, SETTINGS_AGENT);
	if (!agent.IsEmpty()) {
		const auto &offered = m_session.Agents();
		const std::string name(static_cast<LPCTSTR>(agent));
		if (offered.empty() || std::find(offered.begin(), offered.end(), name) != offered.end())
			m_session.SelectAgent(name);
	}
	Layout();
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
	// Follow new text only while the end is visible and nothing is selected.
	SCROLLINFO info = { sizeof(SCROLLINFO), SIF_ALL };
	const bool scrolled = ::GetScrollInfo(hEdit, SB_VERT, &info) != FALSE;
	DWORD first = 0, last = 0;
	::SendMessageW(hEdit, EM_GETSEL, reinterpret_cast<WPARAM>(&first), reinterpret_cast<LPARAM>(&last));
	const bool follow = first == last && (!scrolled || info.nPos + static_cast<int>(info.nPage) >= info.nMax);
	const LRESULT line = ::SendMessageW(hEdit, EM_GETFIRSTVISIBLELINE, 0, 0);

	::SendMessageW(hEdit, WM_SETREDRAW, FALSE, 0);
	int length = ::GetWindowTextLengthW(hEdit);
	const bool trimmed = length > MAX_TRANSCRIPT;
	if (trimmed) {
		::SendMessageW(hEdit, EM_SETSEL, 0, length / 2);
		::SendMessageW(hEdit, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(L""));
		length = ::GetWindowTextLengthW(hEdit);
	}
	::SendMessageW(hEdit, EM_SETSEL, length, length);
	::SendMessageW(hEdit, EM_REPLACESEL, FALSE, reinterpret_cast<LPARAM>(lines.c_str()));
	if (follow || trimmed)
		::SendMessageW(hEdit, EM_SCROLLCARET, 0, 0);
	else {
		::SendMessageW(hEdit, EM_SETSEL, first, last);
		::SendMessageW(hEdit, EM_LINESCROLL, 0, line - ::SendMessageW(hEdit, EM_GETFIRSTVISIBLELINE, 0, 0));
	}
	::SendMessageW(hEdit, WM_SETREDRAW, TRUE, 0);
	::InvalidateRect(hEdit, NULL, TRUE);
}

// The conversation takes the space that is left; everything else keeps its height.
void CAgentPanelDlg::Layout()
{
	if (GetDlgItem(IDC_AGENT_TRANSCRIPT) == NULL) return;	// WM_SIZE before the controls exist
	CRect client;
	GetClientRect(&client);
	const auto place = [&](int id, int left, int top, int right, int bottom) {	// Dialog units
		CRect rect(left, top, right, bottom);
		MapDialogRect(&rect);
		return ::SetWindowPos(GetDlgItem(id)->GetSafeHwnd(), NULL, rect.left, rect.top,
			rect.Width(), rect.Height(), SWP_NOZORDER | SWP_NOACTIVATE);
	};
	// Client size in dialog units, rounded down.
	CRect unit(0, 0, 1000, 1000);
	MapDialogRect(&unit);
	const int right = client.Width() * 1000 / unit.right - 7;
	const int bottom = client.Height() * 1000 / unit.bottom - 7;
	place(IDC_AGENT_STATUS, 129, 9, right, 17);
	place(IDC_AGENT_TRANSCRIPT, 7, 36, right, bottom - 87);
	place(IDC_AGENT_PROMPT_LABEL, 7, bottom - 81, right, bottom - 73);
	place(IDC_AGENT_PROMPT, 7, bottom - 71, right, bottom - 23);
	place(IDC_AGENT_NEW, 7, bottom - 14, 79, bottom);
	place(IDC_AGENT_STOP, right - 106, bottom - 14, right - 56, bottom);
	place(IDOK, right - 50, bottom - 14, right, bottom);
	Invalidate();
}

void CAgentPanelDlg::OnSize(UINT nType, int cx, int cy)
{
	CDialog::OnSize(nType, cx, cy);
	if (nType != SIZE_MINIMIZED) Layout();
}

void CAgentPanelDlg::OnGetMinMaxInfo(MINMAXINFO *lpMMI)
{
	CRect rect(0, 0, 260, 190);
	MapDialogRect(&rect);
	lpMMI->ptMinTrackSize.x = rect.Width();
	lpMMI->ptMinTrackSize.y = rect.Height();
}

void CAgentPanelDlg::UpdateAgents()
{
	HWND hList = GetDlgItem(IDC_AGENT_NAME)->GetSafeHwnd();
	if (m_agents != m_session.Agents()) {
		m_agents = m_session.Agents();
		m_agent.clear();
		::SendMessage(hList, CB_RESETCONTENT, 0, 0);
		for (const auto &name : m_agents)
			::SendMessage(hList, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(name.c_str()));
	}
	if (m_agent != m_session.Agent()) {
		m_agent = m_session.Agent();
		::SendMessage(hList, CB_SELECTSTRING, static_cast<WPARAM>(-1), reinterpret_cast<LPARAM>(m_agent.c_str()));
	}
}

void CAgentPanelDlg::OnSelectAgent()
{
	const LRESULT index = ::SendMessage(GetDlgItem(IDC_AGENT_NAME)->GetSafeHwnd(), CB_GETCURSEL, 0, 0);
	if (index < 0 || static_cast<size_t>(index) >= m_agents.size() || m_agents[index] == m_session.Agent()) return;
	if (!m_session.SelectAgent(m_agents[index])) return;
	AfxGetApp()->WriteProfileString(SETTINGS_SECTION, SETTINGS_AGENT, m_agents[index].c_str());
	if (::GetWindowTextLengthW(GetDlgItem(IDC_AGENT_TRANSCRIPT)->GetSafeHwnd()) > 0)
		Append(L"(" + conv::to_wide(m_agents[index]) + L" starts without the earlier conversation.)\n\n");
	Update();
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
	if (!text.empty()) {
		if (!m_answering) Append(conv::to_wide(m_session.Agent()) + L":\n");
		m_answering = true;
		Append(conv::to_wide(text));
	}
	const Outcome outcome = m_session.TakeOutcome();
	switch (outcome) {
	case Outcome::Done: Append(L"\n"); break;
	case Outcome::Failed: Append(L"(The request failed.)\n\n"); break;
	case Outcome::Cancelled: Append(L"(Stopped. Edits already made can be undone.)\n\n"); break;
	case Outcome::Lost: Append(L"(The agent helper stopped responding.)\n\n"); break;
	case Outcome::None: break;
	}
	if (outcome != Outcome::None) m_answering = false;
	UpdateAgents();

	const State state = m_session.GetState();
	const bool ready = m_session.Connected() && !m_agents.empty();
	const CString access = LocalAgentBridge().AllowWrite() ? _T(" - Editing enabled") : _T(" - Read-only");
	if (!LocalAgentBridge().Enabled())
		SetStatus(_T("Not available: open the tracker with its agent launcher"));
	else if (state == State::Running && m_session.Cancelling())
		SetStatus(_T("Stopping..."));
	else if (state == State::Running)
		SetStatus((m_session.Activity().empty() ? CString(_T("Thinking")) : CString(m_session.Activity().c_str())) + _T("..."));
	else if (!m_session.Connected())
		SetStatus(_T("Not connected: run tools/dnft_agent_panel.py"));
	else if (m_agents.empty())
		SetStatus(_T("No agent found: install Claude Code or Codex"));
	else
		SetStatus((state == State::Queued ? CString(_T("Sending...")) : CString(_T("Ready"))) + access);

	const auto enable = [this](int id, bool enabled) {
		CWnd *pWnd = GetDlgItem(id);
		if ((pWnd->IsWindowEnabled() != FALSE) == enabled) return;
		// A disabled control must not keep the keyboard focus.
		if (!enabled && ::GetFocus() == pWnd->GetSafeHwnd()) GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
		pWnd->EnableWindow(enabled);
	};
	enable(IDOK, state == State::Idle && ready);
	enable(IDC_AGENT_NAME, state == State::Idle && !m_agents.empty());
	enable(IDC_AGENT_STOP, state != State::Idle && !m_session.Cancelling());
}

void CAgentPanelDlg::OnOK()
{
	if (m_session.GetState() != State::Idle || !m_session.Connected() || m_agents.empty()) return;
	HWND hEdit = GetDlgItem(IDC_AGENT_PROMPT)->GetSafeHwnd();
	std::wstring prompt(::GetWindowTextLengthW(hEdit) + 1, L'\0');
	prompt.resize(::GetWindowTextW(hEdit, &prompt[0], static_cast<int>(prompt.size())));
	const std::string bytes = conv::to_utf8(prompt);
	if (bytes.size() > LocalAgentPanel::MaxPrompt) {
		Append(L"(The message is too long.)\n\n");
		return;
	}
	if (!m_session.Submit(bytes)) return;	// Blank
	Append(L"You:\n" + prompt + L"\n\n");
	m_answering = false;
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
	m_answering = false;
	Update();
	::SetWindowTextW(GetDlgItem(IDC_AGENT_TRANSCRIPT)->GetSafeHwnd(), L"");
	GetDlgItem(IDC_AGENT_PROMPT)->SetFocus();
}
