"""Google Places adapter -- for LOCAL businesses with a physical location.

Strong for contractors, clinics, dealers, restaurants, shops: anything with a
storefront and a verified Google listing, returning an address Google already
validates. Weak for B2B manufacturers and remote-first firms with no public
premises; use a B2B database for those.

Places returns the BUSINESS, not a named decision maker. Pair it with an
enrichment step, or accept addressing the owner by role.

    source:
      mode: api
      provider: google_places
      auth: env:GOOGLE_MAPS_API_KEY
      filters:
        query: "HVAC contractor"
        locations: ["Austin, TX", "San Antonio, TX"]
        max_per_location: 60
"""
from __future__ import annotations

import os
import time

import pandas as pd
import requests

from engine.config import Campaign

TEXT_SEARCH = 'https://places.googleapis.com/v1/places:searchText'
FIELDS = ('places.displayName,places.formattedAddress,places.addressComponents,'
          'places.websiteUri,places.nationalPhoneNumber,places.businessStatus,'
          'places.primaryTypeDisplayName,nextPageToken')


def _api_key(campaign: Campaign) -> str:
    auth = str(campaign.source.get('auth', ''))
    key = os.environ.get(auth.split(':', 1)[1], '') if auth.startswith('env:') else auth
    if not key:
        raise RuntimeError(
            'No Google Maps API key. Set the environment variable named in '
            'source.auth. Places billing applies -- roughly $17 per 1,000 '
            'text searches at the time of writing; check current pricing.')
    return key


def _component(components: list[dict], wanted: str, short: bool = False) -> str:
    for component in components or []:
        if wanted in (component.get('types') or []):
            return component.get('shortText' if short else 'longText', '')
    return ''


def fetch(campaign: Campaign) -> tuple[pd.DataFrame, list[str]]:
    key = _api_key(campaign)
    filters = campaign.source.get('filters', {}) or {}
    query = filters.get('query')
    if not query:
        raise RuntimeError("google_places needs source.filters.query, e.g. "
                           "'HVAC contractor'")
    locations = filters.get('locations') or ['United States']
    cap = int(filters.get('max_per_location', 60))

    notes = [f'source: Google Places, {query!r} across {len(locations)} area(s)']
    rows: list[dict] = []
    session = requests.Session()

    for location in locations:
        token, collected = None, 0
        while collected < cap:
            payload = {'textQuery': f'{query} in {location}', 'pageSize': 20}
            if token:
                payload['pageToken'] = token
            response = session.post(
                TEXT_SEARCH, json=payload, timeout=45,
                headers={'Content-Type': 'application/json',
                         'X-Goog-Api-Key': key,
                         'X-Goog-FieldMask': FIELDS})
            if response.status_code == 403:
                raise RuntimeError('Google rejected the key (403). Check that '
                                   'the Places API (New) is enabled and billing '
                                   'is active.')
            response.raise_for_status()
            body = response.json()

            for place in body.get('places', []) or []:
                if place.get('businessStatus') not in (None, 'OPERATIONAL'):
                    continue
                components = place.get('addressComponents', [])
                rows.append({
                    'name': '',                       # Places has no person
                    'title': '',
                    'company': (place.get('displayName') or {}).get('text', ''),
                    'street': ' '.join(x for x in [
                        _component(components, 'street_number'),
                        _component(components, 'route')] if x).strip(),
                    'unit': _component(components, 'subpremise'),
                    'city': _component(components, 'locality')
                            or _component(components, 'postal_town'),
                    'state': _component(components, 'administrative_area_level_1',
                                        short=True),
                    'zip': _component(components, 'postal_code'),
                    'country': _component(components, 'country', short=True),
                    'domain': place.get('websiteUri', ''),
                    'phone': place.get('nationalPhoneNumber', ''),
                    'description': (place.get('primaryTypeDisplayName') or {})
                                   .get('text', ''),
                    'formatted_address': place.get('formattedAddress', ''),
                    'search_area': location,
                })
                collected += 1

            token = body.get('nextPageToken')
            if not token:
                break
            time.sleep(2)          # Places requires a pause before page tokens work

    notes.append(f'retrieved {len(rows)} businesses')
    notes.append('Places returns businesses, not named people -- add a '
                 'decision-maker enrichment step, or address by role.')
    return pd.DataFrame(rows).fillna(''), notes
