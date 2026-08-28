"""CLI mode: shell out to a tool you already use, then read what it wrote.

For anything with a command-line export -- Clay, a homegrown script, a psql
query, an S3 pull. The command must write a CSV to the path given by {out}.

    source:
      mode: cli
      command: "clay export --table hvac-tx --format csv --out {out}"
"""
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile

import pandas as pd

from engine.config import Campaign
from engine.sources import csv_import


def fetch(campaign: Campaign) -> tuple[pd.DataFrame, list[str]]:
    template = campaign.source.get('command')
    timeout = int(campaign.source.get('timeout_seconds', 600))

    out_dir = tempfile.mkdtemp(prefix='gtm-mail-')
    out_path = os.path.join(out_dir, 'source.csv')
    command = template.replace('{out}', out_path)

    notes = [f'source: cli -> {command}']
    result = subprocess.run(
        command if os.name == 'nt' else shlex.split(command),
        shell=os.name == 'nt', capture_output=True, text=True, timeout=timeout)

    if result.returncode != 0:
        raise RuntimeError(
            f'source command failed (exit {result.returncode}):\n'
            f'{(result.stderr or result.stdout or "").strip()[:800]}')

    if not os.path.exists(out_path):
        raise RuntimeError(
            f'the command finished but wrote nothing to {out_path}. Make sure '
            f'it writes a CSV to the {{out}} placeholder.')

    frame, read_notes = csv_import.read_any(out_path)
    notes.extend(read_notes)
    notes.append(f'{len(frame)} rows')
    return frame, notes
