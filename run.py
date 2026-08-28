#!/usr/bin/env python3
"""gtm-mail-engine command line.

    python run.py check                 validate campaign.yaml, touch nothing
    python run.py build                 run the pipeline and write out/
    python run.py verify                re-check an existing out/mail_list.csv
    python run.py ledger                record the last run as mailed

Add --campaign path/to/other.yaml to use a different campaign file.
"""
from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

from engine import config as config_mod
from engine import pipeline, suppression, verify as verify_mod

OUT = 'out'


def _write(frame: pd.DataFrame, name: str) -> str | None:
    if frame is None or frame.empty:
        return None
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    frame.to_csv(path, index=False, encoding='utf-8-sig')
    return path


def _report(campaign, result, verification) -> str:
    lines = [f'# {campaign.name}', '']
    counts = result.counts
    lines += ['## Counts', '',
              f'- source rows: **{counts["input"]}**',
              f'- suppressed (do-not-mail): {counts["suppressed"]}',
              f'- excluded (ICP / geography): {counts["excluded"]}',
              f'- held (fix and re-run): {counts["held"]}',
              f'- **ready to mail: {counts["shipped"]}**', '']

    if campaign.volume and counts['shipped'] < campaign.volume:
        lines += [f'> You asked for {campaign.volume} and the data supports '
                  f'**{counts["shipped"]}**. The list has not been padded. '
                  f'See held.csv and excluded.csv for where the rest went.', '']

    lines += ['## Verification', '', '```', verification.render(), '```', '']

    if result.render_report:
        lines += ['## Copy render', '', '```',
                  result.render_report.summary(), '```', '']

    lines += ['## Run log', '']
    lines += [f'- {note}' if '\n' not in note else f'\n```\n{note}\n```\n'
              for note in result.notes]

    lines += ['', '## Before you print', '',
              '- Spot-check 20 rows against reality. Automated checks cannot '
              'catch everything.',
              '- Run the file through CASS/NCOA if your mail house does not. '
              'These checks confirm internal consistency, not that a delivery '
              'point exists.',
              '- After mailing, run `python run.py ledger` so the next '
              'campaign does not repeat these recipients.']
    return '\n'.join(lines)


def cmd_check(args) -> int:
    campaign = config_mod.load(args.campaign)
    print(f'campaign.yaml is valid: {campaign.name}')
    for warning in campaign.warnings:
        print(f'  warning: {warning}')
    research = campaign.research_variables
    if research:
        print(f'  {len(research)} variable(s) need research: '
              + ', '.join(v['name'] for v in research))
    return 0


def cmd_build(args) -> int:
    campaign = config_mod.load(args.campaign)
    for warning in campaign.warnings:
        print(f'warning: {warning}')

    result = pipeline.run(campaign, offline=args.offline)
    verification = verify_mod.verify(result.shipped, result.counts)

    _write(result.shipped, 'mail_list.csv')
    _write(result.held, 'held.csv')
    _write(result.excluded, 'excluded.csv')
    _write(result.suppressed, 'suppressed.csv')

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, 'run_report.md'), 'w', encoding='utf-8') as fh:
        fh.write(_report(campaign, result, verification))

    print(verification.render())
    print()
    print(f'wrote {OUT}/mail_list.csv ({len(result.shipped)} pieces)')
    print(f'      {OUT}/run_report.md')

    if result.needs_research:
        print()
        print('NEXT: research questions are waiting in out/needs_research.csv.')
        print('Ask Claude to answer them and save out/research_answers.csv, '
              'then run build again.')
        return 0

    if not verification.ok and campaign.on_failure == 'stop':
        return 1
    return 0


def cmd_verify(args) -> int:
    path = os.path.join(OUT, 'mail_list.csv')
    if not os.path.exists(path):
        print(f'{path} not found - run `python run.py build` first')
        return 1
    shipped = pd.read_csv(path, dtype=str).fillna('')
    report = verify_mod.verify(shipped)
    print(report.render())
    return 0 if report.ok else 1


def cmd_ledger(args) -> int:
    campaign = config_mod.load(args.campaign)
    path = os.path.join(OUT, 'mail_list.csv')
    if not os.path.exists(path):
        print(f'{path} not found - nothing to record')
        return 1
    shipped = pd.read_csv(path, dtype=str).fillna('')
    rows = shipped.rename(columns={'mail_name': 'name'}).to_dict('records')
    written = suppression.append_to_ledger(rows, campaign.name)
    print(f'recorded {written} recipient(s) in ledger/mailed.csv')
    print('future runs will skip them unless suppression.cooldown_days says '
          'otherwise')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog='run.py', description='gtm-mail-engine')
    parser.add_argument('command',
                        choices=['check', 'build', 'verify', 'ledger'])
    parser.add_argument('--campaign', default='campaign.yaml')
    parser.add_argument('--offline', action='store_true',
                        help='skip network lookups (ZIP city resolution)')
    args = parser.parse_args()

    try:
        return {'check': cmd_check, 'build': cmd_build,
                'verify': cmd_verify, 'ledger': cmd_ledger}[args.command](args)
    except config_mod.ConfigError as error:
        print(f'\ncampaign.yaml problem:\n\n  {error}\n', file=sys.stderr)
        return 2
    except Exception as error:                       # noqa: BLE001
        print(f'\n{type(error).__name__}: {error}\n', file=sys.stderr)
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
