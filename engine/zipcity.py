"""ZIP -> official USPS city and state, cached on disk.

A supplied City column is often not the mailing city. Exports frequently carry
the person's stated location instead -- someone "in Austin" whose office ZIP
is 94103. Printing that gives you "Austin, CA 94103" on the envelope.

ZIP is the field that survives: derive city and state from it, and keep the
original for audit.

Uses api.zippopotam.us, which is free and needs no key. Results are cached in
zipcity_cache.json so a repeat run costs nothing.
"""
from __future__ import annotations

import json
import os
import concurrent.futures as futures

import requests

CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          '..', 'zipcity_cache.json')
ENDPOINT = 'https://api.zippopotam.us/us/{zip}'
TIMEOUT = 15


def _load_cache() -> dict:
    try:
        with open(CACHE_PATH, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _save_cache(cache: dict) -> None:
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, 'w', encoding='utf-8') as handle:
        json.dump(cache, handle, indent=0, sort_keys=True)


def _fetch(zipcode: str) -> tuple[str, dict | None]:
    try:
        response = requests.get(ENDPOINT.format(zip=zipcode), timeout=TIMEOUT)
        if response.status_code != 200:
            return zipcode, None
        place = response.json()['places'][0]
        return zipcode, {'city': place['place name'],
                         'state': place['state abbreviation']}
    except Exception:
        return zipcode, None


def resolve(zipcodes: list[str], workers: int = 8,
            offline: bool = False) -> dict[str, dict | None]:
    """Look up many ZIPs. Cached hits are free; misses are fetched in parallel.

    offline=True returns cache-only, so tests never touch the network.
    """
    cache = _load_cache()
    wanted = sorted({str(z).strip()[:5] for z in zipcodes
                     if str(z).strip()[:5].isdigit()})
    todo = [z for z in wanted if z not in cache]

    if todo and not offline:
        with futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for zipcode, value in pool.map(_fetch, todo):
                cache[zipcode] = value
        _save_cache(cache)

    return {z: cache.get(z) for z in wanted}


def apply_to_frame(frame, offline: bool = False):
    """Add city/state derived from ZIP, flagging what changed.

    Adds: city_from_zip, state_from_zip, city_corrected, state_corrected.
    Falls back to the supplied values when a ZIP cannot be resolved.
    """
    lookup = resolve(list(frame.get('zip', [])), offline=offline)

    def city_for(zipcode: str) -> str:
        entry = lookup.get(str(zipcode).strip()[:5])
        return entry['city'] if entry else ''

    def state_for(zipcode: str) -> str:
        entry = lookup.get(str(zipcode).strip()[:5])
        return entry['state'] if entry else ''

    out = frame.copy()
    out['city_from_zip'] = out['zip'].map(city_for)
    out['state_from_zip'] = out['zip'].map(state_for)

    supplied_city = out['city'].astype(str).str.strip().str.lower()
    supplied_state = out['state'].astype(str).str.strip().str.upper()

    out['city_corrected'] = (
        (out['city_from_zip'] != '')
        & (out['city_from_zip'].str.lower() != supplied_city)
    ).map({True: 'Y', False: ''})
    out['state_corrected'] = (
        (out['state_from_zip'] != '')
        & (out['state_from_zip'].str.upper() != supplied_state)
    ).map({True: 'Y', False: ''})

    out['city_as_supplied'] = out['city']
    out['state_as_supplied'] = out['state']
    out['city'] = out.apply(
        lambda r: r['city_from_zip'] or r['city_as_supplied'], axis=1)
    out['state'] = out.apply(
        lambda r: r['state_from_zip'] or str(r['state_as_supplied']).upper(),
        axis=1)
    return out
