"""Render your copy against every row before anything is printed.

A merge bug does not look like an error. It looks like a postcard that reads
"congrats on ." or "clients in in New York" -- and you find out after paying
for the print run. This module renders the real copy for every recipient and
fails on the specific shapes that go wrong.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TOKEN_RE = re.compile(r'\{\{\s*([a-zA-Z0-9_]+)\s*\}\}')

# Doubled function word: "in in", "the the", "to to". Almost always a template
# that already contained the word the variable also supplies.
_DOUBLED_WORD = re.compile(
    r'\b(a|an|the|in|on|at|to|of|for|with|and|is|are|your|our)\s+\1\b', re.I)

_EMPTY_SLOT = re.compile(
    r'(?:^|[\s])(?:on|in|at|with|for|about)\s*[.,!?]'      # "congrats on ."
    r'|\(\s*\)'                                            # "()"
    r'|\s,\s*,'                                            # ", ,"
    r'|\s+[.,!?]'                                          # " ." " ,"
)


@dataclass
class RenderIssue:
    row_index: int
    field_name: str
    problem: str
    rendered: str


@dataclass
class RenderReport:
    rendered: list[dict] = field(default_factory=list)
    issues: list[RenderIssue] = field(default_factory=list)
    fallback_counts: dict[str, int] = field(default_factory=dict)
    total_rows: int = 0

    @property
    def ok(self) -> bool:
        return not self.issues

    def summary(self) -> str:
        lines = [f'rendered {self.total_rows} rows, {len(self.issues)} problem(s)']
        for name, count in sorted(self.fallback_counts.items()):
            share = 100 * count / self.total_rows if self.total_rows else 0
            lines.append(f'  fallback used for {name}: {count} '
                         f'({share:.0f}% of rows)')
        for issue in self.issues[:12]:
            lines.append(f'  row {issue.row_index} [{issue.field_name}]: '
                         f'{issue.problem}')
            lines.append(f'      {issue.rendered[:110]}')
        if len(self.issues) > 12:
            lines.append(f'  ... and {len(self.issues) - 12} more')
        return '\n'.join(lines)


def tokens_in(template: str) -> set[str]:
    return set(TOKEN_RE.findall(str(template or '')))


def undefined_tokens(copy_config: dict, available: set[str]) -> set[str]:
    """Tokens used in the copy that nothing will ever fill.

    Checked at config load, before any work happens.
    """
    used: set[str] = set()
    for key, value in (copy_config or {}).items():
        if key == 'max_chars' or not isinstance(value, str):
            continue
        used |= tokens_in(value)
    return used - set(available)


def render_one(template: str, values: dict) -> str:
    """Substitute known tokens; leave unknown ones intact.

    An unknown token must survive so the check can report it. Replacing it
    with an empty string would hide exactly the bug we are looking for.
    """
    def substitute(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            return match.group(0)
        return str(values.get(key) or '')
    text = TOKEN_RE.sub(substitute, str(template or ''))
    return re.sub(r'[ \t]{2,}', ' ', text)


def check(rows: list[dict], copy_config: dict,
          fallbacks_used: dict[int, list[str]] | None = None,
          max_fallback_share: float = 0.5) -> RenderReport:
    """Render the copy for every row and report everything that looks wrong."""
    report = RenderReport(total_rows=len(rows))
    limits = (copy_config or {}).get('max_chars', {}) or {}
    fallbacks_used = fallbacks_used or {}

    for name_list in fallbacks_used.values():
        for name in name_list:
            report.fallback_counts[name] = report.fallback_counts.get(name, 0) + 1

    for index, row in enumerate(rows):
        rendered_row = {}
        for field_name, template in (copy_config or {}).items():
            if field_name == 'max_chars' or not isinstance(template, str):
                continue
            text = render_one(template, row)
            rendered_row[field_name] = text

            leftover = TOKEN_RE.findall(text)
            if leftover:
                report.issues.append(RenderIssue(
                    index, field_name,
                    f'token never filled: {", ".join(leftover)}', text))

            if _DOUBLED_WORD.search(text):
                doubled = _DOUBLED_WORD.search(text).group(0)
                report.issues.append(RenderIssue(
                    index, field_name,
                    f'doubled word: {doubled!r}', text))

            if _EMPTY_SLOT.search(text):
                report.issues.append(RenderIssue(
                    index, field_name,
                    'a variable rendered empty, leaving a gap', text))

            limit = limits.get(field_name)
            if limit and len(text) > int(limit):
                report.issues.append(RenderIssue(
                    index, field_name,
                    f'{len(text)} chars exceeds the {limit} limit', text))

        report.rendered.append(rendered_row)

    # Personalisation that is mostly fallback is not personalisation.
    for name, count in report.fallback_counts.items():
        share = count / report.total_rows if report.total_rows else 0
        if share > max_fallback_share:
            report.issues.append(RenderIssue(
                -1, name,
                f'fallback used on {share:.0%} of rows - this variable is not '
                f'personalising anything', ''))

    return report
