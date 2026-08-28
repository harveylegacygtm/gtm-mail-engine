"""Final checks on a finished mail list.

Everything here is a defect that has actually shipped somewhere. A run that
passes is not guaranteed correct -- it is guaranteed free of these specific,
expensive, hard-to-see mistakes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from engine import addresses


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ''


@dataclass
class VerifyReport:
    checks: list[Check] = field(default_factory=list)
    info: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]

    def render(self) -> str:
        lines = []
        for check in self.checks:
            mark = 'PASS' if check.passed else 'FAIL'
            lines.append(f'  {mark}  {check.name}'
                         + (f'  -> {check.detail}' if check.detail and not check.passed else ''))
        lines.append('')
        for key, value in self.info.items():
            lines.append(f'  {key:<28} {value}')
        lines.append('')
        lines.append('RESULT: ' + ('ALL CHECKS PASS' if self.ok
                                   else f'{len(self.failures)} FAILURE(S)'))
        return '\n'.join(lines)


def _sample(frame: pd.DataFrame, cols: list[str], n: int = 3) -> str:
    present = [c for c in cols if c in frame.columns]
    return str(frame[present].head(n).to_dict('records'))


def verify(shipped: pd.DataFrame, counts: dict | None = None) -> VerifyReport:
    report = VerifyReport()
    add = report.checks.append

    if shipped.empty:
        add(Check('the list is not empty', False,
                  'nothing qualified - read out/run_report.md'))
        return report

    # ---- identity ---------------------------------------------------------
    add(Check('piece_seq is 1..N',
              list(shipped['piece_seq']) == list(range(1, len(shipped) + 1))))

    emails = shipped['email'].astype(str).str.strip().str.lower()
    real = emails[emails != '']
    add(Check('one piece per person', real.nunique() == len(real),
              f'{len(real) - real.nunique()} duplicate email(s)'))

    key = (shipped['mail_name'].astype(str).str.lower() + '|'
           + shipped['street'].astype(str).str.lower() + '|'
           + shipped['zip'].astype(str))
    add(Check('no duplicate name+address', key.nunique() == len(key),
              f'{len(key) - key.nunique()} duplicate(s)'))

    # ---- required fields --------------------------------------------------
    for column in ('mail_name', 'street', 'city', 'state', 'zip'):
        if column not in shipped.columns:
            add(Check(f'{column} present', False, 'column missing entirely'))
            continue
        blank = int((shipped[column].astype(str).str.strip() == '').sum())
        add(Check(f'{column} is never blank', blank == 0, f'{blank} blank'))

    # ---- address mechanics ------------------------------------------------
    bad_states = sorted({s for s in shipped['state'].astype(str).unique()
                         if s not in addresses.STATES})
    add(Check('every state is a USPS code', not bad_states, str(bad_states[:5])))

    zips = shipped['zip'].astype(str)
    add(Check('every ZIP is 5 digits',
              bool(zips.str.fullmatch(r'\d{5}').all()),
              str(zips[~zips.str.fullmatch(r'\d{5}')].head(5).tolist())))

    mismatches = [
        (r.mail_name, r.state, r.zip, addresses.zip_to_state(r.zip))
        for r in shipped.itertuples()
        if addresses.zip_to_state(str(r.zip))
        and addresses.zip_to_state(str(r.zip)) != str(r.state)]
    add(Check('every ZIP agrees with its state', not mismatches,
              str(mismatches[:3])))

    po = shipped[shipped['street'].astype(str).map(addresses.is_po_box)]
    add(Check('no PO Box addresses', po.empty,
              _sample(po, ['mail_name', 'street'])))

    no_number = shipped[~shipped['street'].astype(str).map(
        addresses.has_house_number)]
    add(Check('every street has a house number', no_number.empty,
              _sample(no_number, ['mail_name', 'street'])))

    truncated = shipped[shipped['city'].astype(str).map(
        addresses.city_looks_truncated)]
    add(Check('no truncated city names', truncated.empty,
              _sample(truncated, ['mail_name', 'street', 'city'])))

    # ---- merge readiness --------------------------------------------------
    creds = shipped[shipped['mail_name'].astype(str).str.contains(
        r'(?i)[,]\s*(?:CFP|CFA|CPA|MBA|JD|PhD|MD)\b|[®™]', regex=True, na=False)]
    add(Check('no credentials left in mail_name', creds.empty,
              str(creds['mail_name'].head(4).tolist())))

    copy_columns = [c for c in shipped.columns if c.startswith('copy_')]
    leftovers = []
    for column in copy_columns:
        hits = shipped[shipped[column].astype(str).str.contains(
            r'\{\{', regex=True, na=False)]
        if not hits.empty:
            leftovers.append(f'{column}: {len(hits)} row(s)')
    add(Check('no unfilled merge tokens in rendered copy', not leftovers,
              '; '.join(leftovers)))

    # ---- reconciliation ---------------------------------------------------
    if counts:
        add(Check('counts reconcile with the source',
                  bool(counts.get('reconciles', True)),
                  f'{counts}'))

    # ---- info -------------------------------------------------------------
    report.info['pieces'] = len(shipped)
    if 'company' in shipped.columns:
        report.info['distinct companies'] = shipped['company'].nunique()
    if 'address_confidence' in shipped.columns:
        report.info['address confidence'] = dict(
            shipped['address_confidence'].value_counts())
    if 'icp_fit' in shipped.columns and shipped['icp_fit'].any():
        report.info['ICP grade'] = dict(shipped['icp_fit'].value_counts())
    if 'city_corrected' in shipped.columns:
        report.info['cities rebuilt from ZIP'] = int(
            (shipped['city_corrected'] == 'Y').sum())
    if 'name_incomplete' in shipped.columns:
        report.info['incomplete names flagged'] = int(
            (shipped['name_incomplete'] == 'Y').sum())

    return report
