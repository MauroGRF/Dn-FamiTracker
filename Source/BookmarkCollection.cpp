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

#include "stdafx.h"
#include <algorithm>
#include <string>
#include <vector>
#include <memory>
#include <exception>
#include "Bookmark.h"
#include "BookmarkCollection.h"
#include "FamiTrackerTypes.h" // constants

CBookmarkCollection::CBookmarkCollection()
{
}

std::vector<FrameBatch::Bookmark> CBookmarkCollection::SnapshotFrameBatch() const
{
	std::vector<FrameBatch::Bookmark> result;
	result.reserve(m_pBookmark.size());
	for (const auto &p : m_pBookmark)
		result.push_back({p->m_iFrame,p->m_iRow,
			{p->m_Highlight.First,p->m_Highlight.Second,p->m_Highlight.Offset},p->m_bPersist,p->m_sName});
	return result;
}

bool CBookmarkCollection::MatchesFrameBatch(const std::vector<FrameBatch::Bookmark> &marks) const noexcept
{
	if (marks.size()!=m_pBookmark.size()) return false;
	for (std::size_t i=0;i<marks.size();++i) {
		const auto &a=marks[i]; const auto &b=*m_pBookmark[i];
		if (a.frame!=b.m_iFrame || a.row!=b.m_iRow || a.highlight[0]!=b.m_Highlight.First ||
			a.highlight[1]!=b.m_Highlight.Second || a.highlight[2]!=b.m_Highlight.Offset ||
			a.persist!=b.m_bPersist || a.name!=b.m_sName) return false;
	}
	return true;
}

CBookmarkCollection::Contents CBookmarkCollection::PrepareFrameBatch(const std::vector<FrameBatch::Bookmark> &marks)
{
	Contents result;
	result.reserve(marks.size());
	for (const auto &mark:marks) {
		auto p=std::make_unique<CBookmark>(mark.frame,mark.row);
		p->m_Highlight={mark.highlight[0],mark.highlight[1],mark.highlight[2]};
		p->m_bPersist=mark.persist; p->m_sName=mark.name;
		result.push_back(std::move(p));
	}
	return result;
}

unsigned CBookmarkCollection::GetCount() const
{
	return static_cast<unsigned>(m_pBookmark.size());
}

CBookmark *CBookmarkCollection::GetBookmark(unsigned Index) const
{
	return Index < m_pBookmark.size() ? m_pBookmark[Index].get() : nullptr;
}

bool CBookmarkCollection::AddBookmark(CBookmark *const pMark)
{
	try {
		m_pBookmark.emplace_back(std::unique_ptr<CBookmark>(pMark));
		return true;
	}
	catch (std::exception) {
		return false;
	}
}

bool CBookmarkCollection::SetBookmark(unsigned Index, CBookmark *const pMark)
{
	if (m_pBookmark[Index].get()->IsEqual(*pMark)) return false;
	m_pBookmark[Index].reset(pMark);
	return true;
}

bool CBookmarkCollection::InsertBookmark(unsigned Index, CBookmark *const pMark)
{
	if (Index > m_pBookmark.size()) return false;
	m_pBookmark.insert(m_pBookmark.begin() + Index, std::unique_ptr<CBookmark>(pMark));
	return true;
}

bool CBookmarkCollection::RemoveBookmark(unsigned Index)
{
	if (Index >= m_pBookmark.size()) return false;
	m_pBookmark.erase(m_pBookmark.begin() + Index);
	return true;
}

bool CBookmarkCollection::ClearBookmarks()
{
	if (m_pBookmark.empty()) return false;
	m_pBookmark.clear();
	return true;
}

bool CBookmarkCollection::SwapBookmarks(unsigned A, unsigned B)
{
	if (A == B) return false;
	m_pBookmark[A].swap(m_pBookmark[B]);
	return true;
}

void CBookmarkCollection::InsertFrames(unsigned Frame, unsigned Count)
{
	std::for_each(m_pBookmark.begin(), m_pBookmark.end(),
				  [&] (std::unique_ptr<CBookmark> &a) { if (a->m_iFrame >= Frame) a->m_iFrame += Count; });
}

void CBookmarkCollection::RemoveFrames(unsigned Frame, unsigned Count)
{
	m_pBookmark.erase(
		std::remove_if(m_pBookmark.begin(), m_pBookmark.end(),
			[&] (std::unique_ptr<CBookmark> &a) { return a->m_iFrame >= Frame && a->m_iFrame < Frame + Count; }),
		m_pBookmark.end());
	std::for_each(m_pBookmark.begin(), m_pBookmark.end(),
				  [&] (std::unique_ptr<CBookmark> &a) { if (a->m_iFrame >= Frame) a->m_iFrame -= Count; });
}

void CBookmarkCollection::SwapFrames(unsigned A, unsigned B)
{
	std::for_each(m_pBookmark.begin(), m_pBookmark.end(), [&] (std::unique_ptr<CBookmark> &a) {
		if (a->m_iFrame == A) a->m_iFrame = B;
		else if (a->m_iFrame == B) a->m_iFrame = A;
	});
}

int CBookmarkCollection::GetBookmarkIndex(const CBookmark *const pMark) const
{
	if (unsigned Count = GetCount())
		for (std::size_t i = 0; i < Count; ++i)
			if (m_pBookmark[i].get() == pMark)
				return static_cast<int>(i);
	return -1;
}

CBookmark *CBookmarkCollection::FindAt(unsigned Frame, unsigned Row) const
{
	const CBookmark tmp(Frame, Row);
	auto it = std::find_if(m_pBookmark.begin(), m_pBookmark.end(), [&] (const std::unique_ptr<CBookmark> &a) {
		return *a.get() == tmp;
	});
	return it == m_pBookmark.end() ? nullptr : it->get();
}

void CBookmarkCollection::RemoveAt(unsigned Frame, unsigned Row)
{
	const CBookmark tmp(Frame, Row);
	m_pBookmark.erase(
		std::remove_if(m_pBookmark.begin(), m_pBookmark.end(),
			[&] (const std::unique_ptr<CBookmark> &a) { return *a.get() == tmp; }),
		m_pBookmark.end());
}

CBookmark *CBookmarkCollection::FindNext(unsigned Frame, unsigned Row) const
{
	if (m_pBookmark.empty()) return nullptr;
	CBookmark temp(Frame, Row);
	return std::min_element(m_pBookmark.begin(), m_pBookmark.end(),
					 [&] (const std::unique_ptr<CBookmark> &a, const std::unique_ptr<CBookmark> &b) {
		return static_cast<unsigned>(a->Distance(temp) - 1) < static_cast<unsigned>(b->Distance(temp) - 1);
	})->get();
}

CBookmark *CBookmarkCollection::FindPrevious(unsigned Frame, unsigned Row) const
{
	if (m_pBookmark.empty()) return nullptr;
	CBookmark temp(Frame, Row);
	return std::min_element(m_pBookmark.begin(), m_pBookmark.end(),
					 [&] (const std::unique_ptr<CBookmark> &a, const std::unique_ptr<CBookmark> &b) {
		return static_cast<unsigned>(temp.Distance(*a) - 1) < static_cast<unsigned>(temp.Distance(*b) - 1);
	})->get();
}

bool CBookmarkCollection::SortByName(bool Desc)
{
	static auto sortFunc = [] (const std::unique_ptr<CBookmark> &a, const std::unique_ptr<CBookmark> &b)
		{ return a->m_sName < b->m_sName; };

	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	bool Change = !std::is_sorted(m_pBookmark.begin(), m_pBookmark.end(), sortFunc);
	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	if (!Change) return false;
	std::stable_sort(m_pBookmark.begin(), m_pBookmark.end(), sortFunc);
	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	return true;
}

bool CBookmarkCollection::SortByPosition(bool Desc)
{
	static auto sortFunc = [] (const std::unique_ptr<CBookmark> &a, const std::unique_ptr<CBookmark> &b)
		{ return *a < *b; };

	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	bool Change = !std::is_sorted(m_pBookmark.begin(), m_pBookmark.end(), sortFunc);
	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	if (!Change) return false;
	std::stable_sort(m_pBookmark.begin(), m_pBookmark.end(), sortFunc);
	if (Desc) std::reverse(m_pBookmark.begin(), m_pBookmark.end());
	return true;
}
