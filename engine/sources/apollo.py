"""Apollo.io adapter.

Requires an API key with people/search access -- a paid Apollo plan. If your
plan does not include API access, export a CSV from the Apollo UI and use
source.mode: manual instead. Everything downstream is identical; API mode is
only a faster way to get the same rows.

    source:
      mode: api
      provider: apollo
      auth: env:APOLLO_API_KEY
      filters:
        person_titles: [VP of Sales, Owner, President]
        organization_num_employees_ranges: ["10,200"]
        person_locations: [Texas, Oklahoma]
"""
from __future__ import annotations

import os
import time

import pandas as pd
import requests

from engine.config import Campaign

SEARCH_URL = 'https://api.apollo.io/api/v1/mixed_people/search'
PAGE_SIZE = 100
MAX_PAGES = 25


def _api_key(campaign: Campaign) -> str:
    auth = str(campaign.source.get('auth', ''))
    if auth.startswith('env:'):
        key = os.environ.get(auth.split(':', 1)[1], '')
    else:
        key = auth
    if not key:
        raise RuntimeError(
            'No Apollo API key. Set the environment variable named in '
            'source.auth, or switch to source.mode: manual with a CSV export.')
    return key


def fetch(campaign: Campaign) -> tuple[pd.DataFrame, list[str]]:
    key = _api_key(campaign)
    filters = dict(campaign.source.get('filters', {}) or {})

    # Over-fetch: qualification, geography and suppression all remove rows,
    # so asking for exactly the target volume reliably lands short.
    target = campaign.volume or 250
    wanted = int(target * 1.6)

    notes = [f'source: Apollo API, asking for ~{wanted} to land {target}']
    rows: list[dict] = []
    session = requests.Session()

    for page in range(1, MAX_PAGES + 1):
        payload = dict(filters)
        payload.update({'page': page, 'per_page': PAGE_SIZE})
        response = session.post(
            SEARCH_URL, json=payload, timeout=45,
            headers={'Content-Type': 'application/json',
                     'Cache-Control': 'no-cache',
                     'x-api-key': key})
        if response.status_code == 401:
            raise RuntimeError('Apollo rejected the API key (401).')
        if response.status_code == 403:
            raise RuntimeError(
                'Apollo returned 403. API search usually needs a paid plan; '
                'export a CSV and use source.mode: manual instead.')
        if response.status_code == 429:
            notes.append(f'rate limited at page {page}, backing off')
            time.sleep(10)
            continue
        response.raise_for_status()

        body = response.json()
        people = body.get('people') or body.get('contacts') or []
        if not people:
            break

        for person in people:
            org = person.get('organization') or {}
            rows.append({
                'name': person.get('name', ''),
                'first_name': person.get('first_name', ''),
                'last_name': person.get('last_name', ''),
                'title': person.get('title', ''),
                'email': person.get('email', ''),
                'linkedin': person.get('linkedin_url', ''),
                'company': org.get('name', ''),
                'domain': org.get('primary_domain', '') or org.get('website_url', ''),
                'street': org.get('street_address', '') or '',
                'city': org.get('city', '') or '',
                'state': org.get('state', '') or '',
                'zip': org.get('postal_code', '') or '',
                'country': org.get('country', '') or '',
                'employees': org.get('estimated_num_employees', '') or '',
                'description': org.get('short_description', '') or '',
                'industry': org.get('industry', '') or '',
            })

        if len(rows) >= wanted:
            break

    notes.append(f'retrieved {len(rows)} people')
    if not rows:
        notes.append('Apollo returned nothing -- check your filters.')
    return pd.DataFrame(rows).fillna(''), notes
