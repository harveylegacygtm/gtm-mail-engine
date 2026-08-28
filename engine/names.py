"""Turn a source's name field into something you can print on a mail piece.

Exports carry names in shapes you cannot merge from directly:
    'Dana Whitfield, CFP(R)'   -> Dana Whitfield        / Dana
    'Michael P. Trent CFP'     -> Michael P. Trent      / Michael
    'Robert "Bobby" Feldman'   -> Robert Bobby Feldman  / Robert
    'Nolan B.'                 -> Nolan B.              / Nolan   (flagged)

Addressing someone as "Dana Whitfield, CFP(R)" reads like a database dump.
"""
from __future__ import annotations

import re

# Professional designations seen across finance, legal, real-estate, medical
# and trade lists. Extend freely -- an unknown designation degrades to being
# left in the name, which is visible, rather than to silently mangling it.
DESIGNATIONS = (
    'CFP|CFA|CPA|ChFC|CLU|CIMA|CPWA|AIF|AIFA|AAMS|CRPC|CRPS|APMA|MBA|JD|LLM|'
    'PFS|PFP|EA|RICP|CDFA|CEPA|CExP|MSFP|MSFS|CFF|LUTCF|RMA|WMS|CAIA|FRM|'
    'PhD|MD|DDS|DO|RN|PE|PMP|LEED|AIA|RA|CCIM|SIOR|CPM|GRI|ABR|CRS|'
    'RFC|CFS|CSRIC|CKA|ChSNC|WMCP|BFA|CTFA|CWS|PIM|CIC|CMT|CLTC|CASL|'
    'Esq|CMA|CIA|CISA|CISSP|SHRM-CP|SPHR|PHR'
)

_CREDENTIAL_TAIL = re.compile(r'(?i)[\s,]+(?:' + DESIGNATIONS + r')\.?$')
_SUFFIX = re.compile(r'(?i)[\s,]+(?:Jr|Sr|II|III|IV)\.?$')
_SMART_QUOTES = re.compile(r'["“”‘’]')
_MARKS = re.compile(r'[®™©]')


def clean_name(raw: str) -> str:
    """A printable full name.

    Everything after the first comma is treated as credentials. That holds
    whenever a list is in "First Last, DESIGNATIONS" form -- verify it on a
    new source before trusting it, because a "Last, First" export would need
    the opposite rule. `looks_like_last_first` below does that check.
    """
    text = str(raw or '').split(',')[0]
    text = _MARKS.sub('', text)
    text = _SMART_QUOTES.sub('', text)          # drop nickname quoting
    text = re.sub(r'\s*/\s*.*$', '', text)      # 'Name / Title' shapes
    text = re.sub(r'\s+', ' ', text).strip(' ,.')

    previous = None
    while previous != text:                     # 'Name CFP CPA' needs passes
        previous = text
        text = _CREDENTIAL_TAIL.sub('', text).strip(' ,.')
        text = _SUFFIX.sub('', text).strip(' ,.')

    # keep a trailing initial punctuated: 'Nolan B.' beats 'Nolan B'
    return re.sub(r'\b([A-Z])$', r'\1.', text)


def first_name(raw: str) -> str:
    """The given name, for 'Hi {{first_name}}' style merges."""
    parts = [p for p in clean_name(raw).split() if len(p) > 1 and '.' not in p]
    if parts:
        return parts[0]
    fallback = clean_name(raw).split(' ')
    return fallback[0] if fallback else ''


def last_name(raw: str) -> str:
    parts = [p for p in clean_name(raw).split() if p and not p.endswith('.')]
    return parts[-1] if len(parts) > 1 else ''


def name_is_incomplete(raw: str) -> bool:
    """True when only a first name and a last initial are present.

    Deliverable to a business address, but 'Dear Nolan B.' may not be what
    you want on a printed piece, so it is surfaced rather than hidden.
    """
    return bool(re.match(r'^\S+\s+[A-Z]\.$', clean_name(raw)))


def looks_like_last_first(names: list[str]) -> bool:
    """Detect a 'Last, First' export before clean_name() mangles it.

    Run this on any new source. If the text after the comma reads like a given
    name rather than a designation, the comma rule must be inverted.
    """
    suspicious = 0
    checked = 0
    for raw in names:
        if ',' not in str(raw or ''):
            continue
        checked += 1
        tail = str(raw).split(',', 1)[1].strip()
        if re.fullmatch(r'[A-Z][a-z]{2,}', tail):
            suspicious += 1
    return checked > 0 and suspicious / checked > 0.5


def profile_url_matches(url: str, raw_name: str) -> bool | None:
    """Does a social profile URL plausibly belong to this person?

    Returns None when there is nothing to judge (no URL, or a branded vanity
    handle). A wrong profile is worse than no profile, but a vanity slug like
    '/in/fluentfinancial' is legitimately someone's own profile, so this
    never asserts a mismatch it cannot support.
    """
    text = str(url or '')
    slug_match = re.search(r'/in/([^/?&]+)', text)
    if not slug_match:
        return None
    slug = slug_match.group(1).lower()
    given, family = first_name(raw_name).lower(), last_name(raw_name).lower()
    if (len(given) > 2 and given in slug) or (len(family) > 2 and family in slug):
        return True
    # A slug with no personal-name content at all is a brand handle, not
    # evidence of the wrong person.
    if not re.search(r'[a-z]{3,}-[a-z]{3,}|\d{4,}', slug):
        return None
    return False


def unwrap_redirect(url: str) -> str:
    """Pull the real profile URL out of a search-engine redirect wrapper."""
    text = str(url or '')
    if 'google.com/url' in text or 'bing.com/ck' in text:
        inner = re.search(r'url=(https?://[^&]+)', text)
        return inner.group(1) if inner else ''
    return text.split('?')[0] if text else ''
