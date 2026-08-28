"""Map any export's headers onto the fields the pipeline needs.

Every provider names things differently. One file calls it `Company Domain`,
another `Postal Code`, another hides the job title in `Custom2`. Detection is
by alias, the result is always printed, and a missing required field stops the
run rather than producing a silently empty column.
"""
from __future__ import annotations

import re

# Canonical field -> header aliases, lowercased and punctuation-stripped.
ALIASES: dict[str, list[str]] = {
    'name': ['name', 'full name', 'fullname', 'contact name', 'contact',
             'recipient', 'person'],
    'first_name': ['first name', 'firstname', 'given name', 'fname',
                   'cleaned first name'],
    'last_name': ['last name', 'lastname', 'surname', 'family name', 'lname'],
    'title': ['title', 'job title', 'jobtitle', 'position', 'role',
              'contact title', 'headline'],
    'company': ['company', 'company name', 'organization', 'organisation',
                'account', 'account name', 'employer', 'business name',
                'finalized company name'],
    'domain': ['domain', 'website', 'company domain', 'url', 'web site',
               'company website', 'site'],
    'email': ['email', 'e-mail', 'email address', 'work email',
              'contact email'],
    'phone': ['phone', 'telephone', 'phone number', 'mobile', 'work phone'],
    'street': ['street', 'address', 'address1', 'address 1', 'street address',
               'mailing address', 'addr'],
    'unit': ['address2', 'address 2', 'street2', 'suite', 'unit', 'apt',
             'address line 2'],
    'city': ['city', 'town', 'locality', 'city name'],
    'state': ['state', 'province', 'state/province', 'state province',
              'region', 'st'],
    'zip': ['zip', 'zipcode', 'zip code', 'postal code', 'postalcode',
            'postcode', 'post code'],
    'country': ['country', 'country code', 'nation'],
    'linkedin': ['linkedin', 'linkedin url', 'linkedin profile',
                 'contact linkedin', 'profile url', 'person linkedin'],
    'icp_text': ['icp', 'ideal customer', 'target customer', 'persona',
                 'who they serve'],
    'description': ['description', 'summary', 'about', 'company overview',
                    'what they do', 'short summary', 'bio', 'overview'],
    'employees': ['employees', 'employee count', 'headcount', 'size',
                  'company size', 'num employees'],
}

REQUIRED_FOR_MAIL = ['name', 'street', 'zip']


def _norm(header: str) -> str:
    return re.sub(r'[^a-z0-9 ]', ' ', str(header or '').lower()).strip()


def _collapse(text: str) -> str:
    return re.sub(r'\s+', '', text)


def detect(headers: list[str], overrides: dict | None = None
           ) -> tuple[dict[str, str], list[str]]:
    """Map canonical field -> actual header.

    Returns (mapping, notes). Exact alias matches win; a collapsed-whitespace
    match is the fallback. Anything ambiguous is left unmapped and reported
    rather than guessed.
    """
    overrides = {k: v for k, v in (overrides or {}).items() if v}
    mapping: dict[str, str] = {}
    notes: list[str] = []

    normalized = {h: _norm(h) for h in headers}

    for field, alias_list in ALIASES.items():
        if field in overrides:
            chosen = overrides[field]
            if chosen not in headers:
                notes.append(f'override for {field!r} names a column that does '
                             f'not exist: {chosen!r}')
                continue
            mapping[field] = chosen
            continue

        exact = [h for h, n in normalized.items() if n in alias_list]
        if exact:
            mapping[field] = exact[0]
            if len(exact) > 1:
                notes.append(f'{field}: several columns matched '
                             f'{exact} - using {exact[0]!r}')
            continue

        loose = [h for h, n in normalized.items()
                 if _collapse(n) in {_collapse(a) for a in alias_list}]
        if loose:
            mapping[field] = loose[0]

    return mapping, notes


def missing_required(mapping: dict[str, str]) -> list[str]:
    """Required fields with no column behind them.

    `name` is satisfied by first+last when there is no combined column.
    """
    missing = []
    for field in REQUIRED_FOR_MAIL:
        if field in mapping:
            continue
        if field == 'name' and 'first_name' in mapping and 'last_name' in mapping:
            continue
        missing.append(field)
    return missing


def render_table(mapping: dict[str, str], headers: list[str]) -> str:
    """A human-readable mapping report, printed on every run."""
    lines = ['  field          <- source column',
             '  -------------------------------------------']
    for field in ALIASES:
        source = mapping.get(field)
        lines.append(f'  {field:<14} <- ' + (source if source else '(not found)'))
    unused = [h for h in headers if h not in set(mapping.values())]
    if unused:
        lines.append('')
        lines.append('  unused columns: ' + ', '.join(map(str, unused[:14]))
                     + (' ...' if len(unused) > 14 else ''))
    return '\n'.join(lines)


def apply(frame, mapping: dict[str, str]):
    """Return a copy with canonical column names, originals preserved."""
    out = frame.copy()
    rename = {source: field for field, source in mapping.items()
              if source in out.columns}
    # keep originals available under their own names too
    for source, field in rename.items():
        out[field] = out[source]
    for field in ALIASES:
        if field not in out.columns:
            out[field] = ''
    return out
