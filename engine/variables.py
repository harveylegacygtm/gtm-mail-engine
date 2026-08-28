"""Resolve the personalization variables declared in campaign.yaml.

Methods split cleanly in two:

  deterministic  derived, derived_from_zip, from_column, static
                 resolved here, offline, same answer every time

  research       web_search, llm
                 cannot be resolved by plain Python. The pipeline writes
                 out/needs_research.csv, Claude Code fills the answer column,
                 and the pipeline is re-run to pick the answers up.

That split is deliberate. The deterministic parts stay reproducible and
testable; the judgement parts are explicit, reviewable, and cached, so a
re-run never repeats research you have already paid for.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import pandas as pd

RESEARCH_FILE = 'out/needs_research.csv'
ANSWERS_FILE = 'out/research_answers.csv'


@dataclass
class Resolution:
    values: pd.DataFrame                                  # one column per variable
    fallbacks_used: dict[int, list[str]] = field(default_factory=dict)
    held: dict[int, list[str]] = field(default_factory=dict)   # row -> missing required
    research_needed: pd.DataFrame | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def needs_research(self) -> bool:
        return (self.research_needed is not None
                and not self.research_needed.empty)


DERIVED_SOURCES = {
    'first_name': 'first_name',
    'last_name': 'last_name',
    'name': 'name',
    'company': 'company',
    'title': 'title',
    'city': 'city',
    'state': 'state',
    'zip': 'zip',
    'street': 'street',
    'email': 'email',
    'domain': 'domain',
}


def _load_answers() -> dict[tuple[str, str], str]:
    """Previously researched answers, keyed by (variable, row key)."""
    if not os.path.exists(ANSWERS_FILE):
        return {}
    frame = pd.read_csv(ANSWERS_FILE, dtype=str).fillna('')
    return {(r['variable'], r['row_key']): r.get('answer', '')
            for _, r in frame.iterrows()}


def _row_key(row: pd.Series) -> str:
    """Stable identity for a row, so answers survive a re-run."""
    for field_name in ('email', 'domain', 'company'):
        value = str(row.get(field_name, '') or '').strip().lower()
        if value:
            return value
    return str(row.get('name', '') or '').strip().lower()


def resolve(frame: pd.DataFrame, variables: list[dict]) -> Resolution:
    """Fill every declared variable, or explain why a row cannot ship."""
    values = pd.DataFrame(index=frame.index)
    fallbacks: dict[int, list[str]] = {}
    held: dict[int, list[str]] = {}
    notes: list[str] = []
    research_rows: list[dict] = []
    answers = _load_answers()

    for variable in variables:
        name = variable['name']
        method = variable['method']
        required = bool(variable.get('required', False))
        fallback = variable.get('fallback', '')

        if method in ('derived', 'derived_from_zip'):
            source = DERIVED_SOURCES.get(name, name)
            column = frame[source] if source in frame.columns else pd.Series(
                [''] * len(frame), index=frame.index)
            resolved = column.astype(str).str.strip()

        elif method == 'from_column':
            source = variable.get('column', name)
            if source not in frame.columns:
                raise KeyError(
                    f"variable {name!r} reads column {source!r}, which is not "
                    f"in the source data. Available: "
                    f"{', '.join(list(frame.columns)[:20])}")
            resolved = frame[source].astype(str).str.strip()

        elif method == 'static':
            resolved = pd.Series([str(variable.get('value', ''))] * len(frame),
                                 index=frame.index)

        elif method in ('web_search', 'llm'):
            found = []
            for index, row in frame.iterrows():
                key = _row_key(row)
                answer = answers.get((name, key), '')
                found.append(answer)
                if not answer:
                    research_rows.append({
                        'variable': name,
                        'row_key': key,
                        'question': variable.get('question', ''),
                        'company': row.get('company', ''),
                        'name': row.get('name', ''),
                        'domain': row.get('domain', ''),
                        'city': row.get('city', ''),
                        'state': row.get('state', ''),
                        'answer': '',
                    })
            resolved = pd.Series(found, index=frame.index)
            filled = int((resolved.str.strip() != '').sum())
            notes.append(f'{name}: {filled}/{len(frame)} answered from '
                         f'{ANSWERS_FILE}')
        else:
            raise ValueError(f'variable {name!r} has unknown method {method!r}')

        blank = resolved.str.strip() == ''
        for position, is_blank in enumerate(blank):
            if not is_blank:
                continue
            row_index = frame.index[position]
            if required:
                held.setdefault(row_index, []).append(name)
            else:
                fallbacks.setdefault(row_index, []).append(name)

        if not required and fallback:
            resolved = resolved.where(~blank, str(fallback))

        values[name] = resolved

    research_frame = pd.DataFrame(research_rows) if research_rows else None
    return Resolution(values=values, fallbacks_used=fallbacks, held=held,
                      research_needed=research_frame, notes=notes)


def write_research_queue(research: pd.DataFrame, path: str = RESEARCH_FILE) -> str:
    """Write the questions Claude Code needs to answer, deduplicated."""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    research.drop_duplicates(['variable', 'row_key']).to_csv(
        path, index=False, encoding='utf-8-sig')
    return path
