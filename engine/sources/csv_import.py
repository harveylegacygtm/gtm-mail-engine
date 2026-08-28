"""Manual mode: you export the list yourself and point at the file.

Works with any provider on any plan tier, needs no credentials, and is the
default for that reason. Handles the encoding and delimiter variation that
real exports arrive with.
"""
from __future__ import annotations

import csv
import os

import pandas as pd

from engine.config import Campaign

ENCODINGS = ['utf-8-sig', 'utf-8', 'cp1252', 'latin-1']


def _sniff_delimiter(path: str, encoding: str) -> str:
    with open(path, encoding=encoding, errors='ignore') as handle:
        sample = handle.read(8192)
    try:
        return csv.Sniffer().sniff(sample, delimiters=',;\t|').delimiter
    except csv.Error:
        return ','


def read_any(path: str) -> tuple[pd.DataFrame, list[str]]:
    """Read a CSV or Excel export without losing leading zeros.

    Everything is read as text: a ZIP of 06405 must not become the number
    6405, and an account id must not become scientific notation.
    """
    notes: list[str] = []
    if not os.path.exists(path):
        raise FileNotFoundError(f'source file not found: {path}')

    if path.lower().endswith(('.xlsx', '.xls')):
        frame = pd.read_excel(path, dtype=str)
        notes.append(f'read Excel: {os.path.basename(path)}')
        return frame.fillna(''), notes

    last_error: Exception | None = None
    for encoding in ENCODINGS:
        try:
            delimiter = _sniff_delimiter(path, encoding)
            frame = pd.read_csv(path, dtype=str, encoding=encoding,
                                sep=delimiter, low_memory=False,
                                skipinitialspace=True)
            notes.append(f'read {os.path.basename(path)} as {encoding}'
                         + (f" (delimiter {delimiter!r})" if delimiter != ',' else ''))
            frame.columns = [str(c).strip().strip('"') for c in frame.columns]
            return frame.fillna(''), notes
        except (UnicodeDecodeError, UnicodeError) as error:
            last_error = error
            continue

    raise RuntimeError(f'could not decode {path}: {last_error}')


def fetch(campaign: Campaign) -> tuple[pd.DataFrame, list[str]]:
    path = campaign.source.get('file')
    frame, notes = read_any(path)
    notes.insert(0, f'source: manual file, {len(frame)} rows')
    return frame, notes
