#pragma once

#include <algorithm>
#include <cstddef>
#include <memory>
#include <new>
#include <utility>
#include <stdexcept>
#include <type_traits>
#include <vector>

// Detached preparation is allowed to fail. Publication/undo/redo only exchange
// owned pointers under the caller's document lock; they never allocate or notify.
// This helper deliberately knows nothing about MFC, identity or native history.
template<class Note, std::size_t Rows>
class PatternBatchStorage {
public:
    static constexpr std::size_t MaxCells = 512;
    struct Cell {
        unsigned channel, pattern, row;
        Note before, after;
    };
    using Allocator = std::unique_ptr<Note[]> (*)();

    template<std::size_t Channels, std::size_t Patterns>
    static PatternBatchStorage Prepare(Note *const (&slots)[Channels][Patterns],
            const std::vector<Cell> &cells, Allocator allocate = Allocate) {
        static_assert(std::is_nothrow_copy_assignable<Note>::value,
                      "Pattern notes must have nonthrowing value assignment");
        if (cells.size() > MaxCells) throw std::invalid_argument("batch size");
        // Validate every address, duplicate and before-cell before any staging.
        for (std::size_t i = 0; i < cells.size(); ++i) {
            const auto &cell = cells[i];
            if (cell.channel >= Channels || cell.pattern >= Patterns || cell.row >= Rows)
                throw std::invalid_argument("batch address");
            for (std::size_t j = 0; j < i; ++j)
                if (cell.channel == cells[j].channel && cell.pattern == cells[j].pattern &&
                        cell.row == cells[j].row)
                    throw std::invalid_argument("duplicate batch cell");
            const auto *old = slots[cell.channel][cell.pattern];
            if (!((old ? old[cell.row] : Note {}) == cell.before))
                throw std::invalid_argument("batch conflict");
        }
        PatternBatchStorage result;
        result.patterns_.reserve(cells.size());
        for (const auto &cell : cells) {
            if (cell.before == cell.after) continue;
            auto found = std::find_if(result.patterns_.begin(), result.patterns_.end(),
                [&](const Pattern &p) { return p.channel == cell.channel && p.pattern == cell.pattern; });
            if (found == result.patterns_.end()) {
                Pattern staged;
                staged.channel = cell.channel;
                staged.pattern = cell.pattern;
                const auto *old = slots[cell.channel][cell.pattern];
                staged.originallyAllocated = old != nullptr;
                if (old) {
                    staged.baseline = allocate();
                    if (!staged.baseline) throw std::bad_alloc();
                    std::copy_n(old, Rows, staged.baseline.get());
                }
                staged.alternate = allocate();
                if (!staged.alternate) throw std::bad_alloc();
                if (old) std::copy_n(old, Rows, staged.alternate.get());
                else std::fill_n(staged.alternate.get(), Rows, Note {});
                result.patterns_.push_back(std::move(staged));
                found = result.patterns_.end() - 1;
            }
            found->alternate[cell.row] = cell.after;
        }
        return result;
    }

    template<std::size_t Channels, std::size_t Patterns>
    bool Matches(Note *const (&slots)[Channels][Patterns]) const {
        if (!checkingBefore_) return false;
        for (const auto &p : patterns_) {
            if (p.channel >= Channels || p.pattern >= Patterns) return false;
            const auto *live = slots[p.channel][p.pattern];
            if ((live != nullptr) != p.originallyAllocated) return false;
            if (live)
                for (std::size_t row = 0; row < Rows; ++row)
                    if (!(live[row] == p.baseline[row])) return false;
        }
        return true;
    }

    template<std::size_t Channels, std::size_t Patterns>
    bool Exchange(Note *(&slots)[Channels][Patterns]) noexcept {
        // Validate the complete table shape before publishing the first slot.
        for (const auto &p : patterns_)
            if (p.channel >= Channels || p.pattern >= Patterns) return false;
        for (auto &p : patterns_) {
            auto *old = slots[p.channel][p.pattern];
            slots[p.channel][p.pattern] = p.alternate.release();
            // alternate is empty after release: reset adopts, never deletes old.
            p.alternate.reset(old);
        }
        return true;
    }

    // Only after initial publication/revalidation. Keep the alternate ownership
    // for every undo/redo, including nullptr for a previously unallocated slot.
    void ReleaseBaseline() noexcept {
        for (auto &p : patterns_) p.baseline.reset();
        checkingBefore_ = false;
    }
    std::size_t PatternCount() const noexcept { return patterns_.size(); }

private:
    static std::unique_ptr<Note[]> Allocate() { return std::make_unique<Note[]>(Rows); }
    struct Pattern {
        unsigned channel = 0, pattern = 0;
        bool originallyAllocated = false;
        std::unique_ptr<Note[]> baseline, alternate;
    };
    std::vector<Pattern> patterns_;
    bool checkingBefore_ = true;
};
