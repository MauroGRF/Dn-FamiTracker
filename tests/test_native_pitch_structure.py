"""Narrow native-source tripwires, NOT MFC behavioral/compilation proof.

Added after the initial native unit's disclosed RED chronology gap. These two
checks observe the specific B1/B2 omissions before their correction only.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def function_tokens(path, signature):
    """Extract one balanced function body, skipping comments and quoted literals.

    No regex over the translation unit: locate the exact signature, then lex
    only its body until its matching closing brace.
    """
    source = (ROOT / path).read_text(encoding='utf-8')
    signature_at = source.index(signature)
    cursor = source.index('{', signature_at + len(signature))
    depth = 0
    tokens = []
    while cursor < len(source):
        char = source[cursor]
        if source.startswith('//', cursor):
            end = source.find('\n', cursor + 2)
            cursor = len(source) if end < 0 else end + 1
            continue
        if source.startswith('/*', cursor):
            cursor = source.index('*/', cursor + 2) + 2
            continue
        if char in ('"', "'"):
            quote = char
            cursor += 1
            while cursor < len(source):
                char = source[cursor]
                cursor += 1
                if char == '\\':
                    cursor += 1
                elif char == quote:
                    break
            else:
                raise AssertionError('Unterminated quoted literal in ' + signature)
            tokens.append('<literal>')
            continue
        if char.isspace():
            cursor += 1
            continue
        if char.isalnum() or char == '_':
            end = cursor + 1
            while end < len(source) and (source[end].isalnum() or source[end] == '_'):
                end += 1
            tokens.append(source[cursor:end])
            cursor = end
            continue
        tokens.append(char)
        cursor += 1
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return tokens
    raise AssertionError('Unterminated function body: ' + signature)


def sequence_at(tokens, sequence):
    for index in range(len(tokens) - len(sequence) + 1):
        if tokens[index:index + len(sequence)] == sequence:
            return index
    raise AssertionError('Missing token sequence: ' + ' '.join(sequence))


class NativePitchStructureTests(unittest.TestCase):
    def test_stale_history_preserves_modified_baseline_before_clear(self):
        body = function_tokens('Source/MainFrm.cpp',
                               'bool CMainFrame::InvalidateAgentHistory()')
        self.assertIn('IsModified', body,
                      'B1: stale-history clearing does not observe the unsaved baseline')
        stale_gate = sequence_at(body, ['if', '(', '!', 'AgentHistoryStale', '(', ')',
                                        ')', 'return', 'false', ';'])
        active_doc = sequence_at(body, ['GetActiveDocument', '(', ')'])
        conditional_mark = sequence_at(body, ['if', '(', 'doc', '&', '&', 'doc', '-', '>',
            'IsModified', '(', ')', ')', 'doc', '-', '>', 'SetExceededFlag', '(', 'true', ')', ';'])
        clear = sequence_at(body, ['ResetUndo', '(', ')', ';'])
        self.assertLess(stale_gate, active_doc)  # No-agent path remains untouched.
        self.assertLess(active_doc, conditional_mark)  # Current document, not a stale token's owner.
        self.assertLess(conditional_mark, clear)  # Clean/new docs are not marked exceeded.
        self.assertNotIn('SetModifiedFlag', body)

    def test_repopulate_renews_identity_after_copy_before_replacement(self):
        body = function_tokens('Source/FamiTrackerDoc.cpp',
                               'void CFamiTrackerDoc::PopulateUniquePatterns(unsigned int Track)')
        self.assertIn('RenewAgentIdentity', body,
                      'B2: populated replacement can retain the previous preview identity')
        copied = sequence_at(body, ['memcpy', '('])
        renew = sequence_at(body, ['RenewAgentIdentity', '(', ')', ';'])
        release = sequence_at(body, ['SAFE_RELEASE', '(', 'pTrack', ')', ';'])
        replace = sequence_at(body, ['m_pTracks', '[', 'Track', ']', '=', 'pNew', ';'])
        self.assertLess(copied, renew)
        self.assertLess(renew, release)
        self.assertLess(release, replace)
        # Renewal is at body scope after all copy loops, not inside a copy iteration.
        self.assertEqual(body[:renew].count('{') - body[:renew].count('}'), 1)


if __name__ == '__main__':
    unittest.main()
