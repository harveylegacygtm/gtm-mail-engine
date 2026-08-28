"""Source adapters. Every one returns the same shape, so everything
downstream is identical no matter where the data came from.

    fetch(campaign) -> (DataFrame, notes)

The DataFrame carries the source's own columns; column mapping happens next,
in engine.columns.
"""
from __future__ import annotations

from engine.config import Campaign


def get_adapter(campaign: Campaign):
    mode = str(campaign.source.get('mode', 'manual')).lower()

    if mode == 'manual':
        from engine.sources import csv_import
        return csv_import
    if mode == 'cli':
        from engine.sources import cli_export
        return cli_export
    if mode == 'api':
        provider = str(campaign.source.get('provider', '')).lower()
        if provider == 'apollo':
            from engine.sources import apollo
            return apollo
        if provider == 'google_places':
            from engine.sources import google_places
            return google_places
        raise NotImplementedError(
            f"No API adapter for provider {provider!r} yet. Export a CSV from "
            f"{provider or 'your tool'} and use source.mode: manual -- the "
            f"rest of the pipeline is identical.")
    raise ValueError(f'unknown source.mode: {mode!r}')
