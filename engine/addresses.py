"""US mailing-address validation.

Every rule here exists because it caught a real defect that produced
plausible-looking but wrong output. See tests/test_addresses.py -- each rule
has a regression test with the case that motivated it.

Nothing in this module guesses. A value is either validated, or reported as
unvalidated with a reason.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# ZIP3 -> state. Used to catch parse errors that are internally plausible,
# e.g. "Atlanta, CA 30301": a real city, a real state, a real ZIP, but the
# ZIP belongs to Georgia. No single-field check catches that.
#
# 201 is Northern Virginia (Dulles/Gainesville/Leesburg), NOT DC. Getting that
# wrong silently rejected valid NoVA addresses as bad parses.
# --------------------------------------------------------------------------
ZIP3_RANGES: list[tuple[int, int, str]] = [
    (5, 5, 'NY'), (6, 9, 'PR'), (10, 27, 'MA'), (28, 29, 'RI'), (30, 38, 'NH'),
    (39, 49, 'ME'), (50, 59, 'VT'), (60, 69, 'CT'), (70, 89, 'NJ'),
    (100, 149, 'NY'), (150, 196, 'PA'), (197, 199, 'DE'), (200, 200, 'DC'),
    (201, 201, 'VA'), (202, 205, 'DC'), (206, 212, 'MD'), (214, 219, 'MD'),
    (220, 246, 'VA'), (247, 268, 'WV'), (270, 289, 'NC'), (290, 299, 'SC'),
    (300, 319, 'GA'), (320, 349, 'FL'), (350, 369, 'AL'), (370, 385, 'TN'),
    (386, 397, 'MS'), (398, 399, 'GA'), (400, 427, 'KY'), (430, 459, 'OH'),
    (460, 479, 'IN'), (480, 499, 'MI'), (500, 528, 'IA'), (530, 549, 'WI'),
    (550, 567, 'MN'), (570, 577, 'SD'), (580, 588, 'ND'), (590, 599, 'MT'),
    (600, 629, 'IL'), (630, 658, 'MO'), (660, 679, 'KS'), (680, 693, 'NE'),
    (700, 714, 'LA'), (716, 729, 'AR'), (730, 732, 'OK'), (733, 733, 'TX'),
    (734, 749, 'OK'), (750, 799, 'TX'), (800, 816, 'CO'), (820, 831, 'WY'),
    (832, 838, 'ID'), (840, 847, 'UT'), (850, 865, 'AZ'), (870, 884, 'NM'),
    (885, 885, 'TX'), (889, 898, 'NV'), (900, 961, 'CA'), (967, 968, 'HI'),
    (969, 969, 'GU'), (970, 979, 'OR'), (980, 994, 'WA'), (995, 999, 'AK'),
]

STATES = {
    'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'DC', 'FL', 'GA', 'HI',
    'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD', 'MA', 'MI', 'MN',
    'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ', 'NM', 'NY', 'NC', 'ND', 'OH',
    'OK', 'OR', 'PA', 'RI', 'SC', 'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA',
    'WV', 'WI', 'WY', 'PR', 'VI', 'GU', 'AS', 'MP',
}

FULL_TO_ABBR = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR',
    'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT',
    'delaware': 'DE', 'district of columbia': 'DC', 'florida': 'FL',
    'georgia': 'GA', 'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL',
    'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY',
    'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD', 'massachusetts': 'MA',
    'michigan': 'MI', 'minnesota': 'MN', 'mississippi': 'MS',
    'missouri': 'MO', 'montana': 'MT', 'nebraska': 'NE', 'nevada': 'NV',
    'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM',
    'new york': 'NY', 'north carolina': 'NC', 'north dakota': 'ND',
    'ohio': 'OH', 'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA',
    'rhode island': 'RI', 'south carolina': 'SC', 'south dakota': 'SD',
    'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT',
    'virginia': 'VA', 'washington': 'WA', 'west virginia': 'WV',
    'wisconsin': 'WI', 'wyoming': 'WY', 'puerto rico': 'PR',
}

US_COUNTRY_VALUES = {
    'us', 'usa', 'u.s.', 'u.s.a.', 'united states', 'united states of america',
    'america', 'us of a',
}

PO_BOX_RE = re.compile(r'P\.?\s*O\.?\s*BOX|POST\s+OFFICE\s+BOX|POST\s+BOX', re.I)

# A trailing directional must be a STANDALONE token. Without the lookahead,
# "[NSEW]" happily consumes the first letter of the following city, turning
# "Way, Waymart PA" into street "Way W" + city "aymart".
_DIRECTIONAL = r'(?:N|S|E|W|NE|NW|SE|SW)\.?'

_STREET_SUFFIX = (
    r'(?:street|st|avenue|ave|boulevard|blvd|road|rd|drive|dr|lane|ln|way|'
    r'court|ct|place|pl|parkway|pkwy|highway|hwy|circle|cir|terrace|ter|'
    r'trail|trl|pike|loop|row|square|sq|plaza|industrial|park|expressway|expy)'
)

# Full state names must precede the bare two-letter alternative, or
# "[A-Za-z]{2}" clips the first two letters off "Pennsylvania".
_STATE_ALT = '(?:' + '|'.join(
    sorted((re.escape(k) for k in FULL_TO_ABBR), key=len, reverse=True)
) + r'|[A-Za-z]{2})'

STREET_CITY_STATE_ZIP_RE = re.compile(
    r'(?P<street>(?:P\.?\s?O\.?\s+Box\s+\d+)|(?:\d{1,6}[A-Za-z]?\s+'
    r'(?:' + _DIRECTIONAL + r'\s+)?[A-Za-z0-9\'\.\-&]+'
    r'(?:\s+[A-Za-z0-9\'\.\-&]+){0,5}?\s+' + _STREET_SUFFIX +
    r'\b\.?(?:\s+' + _DIRECTIONAL + r'(?=[\s,]|$))?))'
    r'(?P<unit>(?:[\s,]{0,3}'
    r'(?:suite|ste|unit|bldg|building|floor|fl|#|apt)\.?\s*[A-Za-z0-9\-]+))?'
    r'[\s,]{0,4}(?P<city>[A-Za-z][A-Za-z \.\'\-]{1,28}?)'
    r'[\s,]{1,4}(?P<state>' + _STATE_ALT + r')\.?[\s,]{1,4}'
    r'(?P<zip>\d{5})(?:-\d{4})?\b',
    re.I,
)

# The state alternation is case-folded on its own so that
# "Gardena, California 90248" matches, while the city stays case-sensitive so
# lowercase prose cannot masquerade as a city name.
CITY_STATE_ZIP_RE = re.compile(
    r'(?P<city>[A-Z][A-Za-z\.\'\-]+(?:[ ][A-Z][A-Za-z\.\'\-]+){0,3})'
    r'[\s,]{1,4}(?P<state>(?i:' + _STATE_ALT + r'))\.?[\s,]{1,4}'
    r'(?P<zip>\d{5})(?:-\d{4})?\b'
)


def zip_to_state(zipcode: str) -> str | None:
    """Which state a 5-digit ZIP should belong to, or None if unmapped."""
    digits = re.sub(r'\D', '', str(zipcode or ''))[:5]
    if len(digits) < 3:
        return None
    prefix = int(digits[:3])
    for low, high, state in ZIP3_RANGES:
        if low <= prefix <= high:
            return state
    return None


def normalize_state(value: str) -> str:
    """'california' / 'CA' / 'Ca.' -> 'CA'. Unrecognised input -> ''."""
    text = str(value or '').strip().rstrip('.')
    if len(text) == 2 and text.upper() in STATES:
        return text.upper()
    return FULL_TO_ABBR.get(text.lower(), '')


def normalize_zip(value: str) -> str:
    """Five digits, leading zeros preserved.

    A ZIP read from a spreadsheet often arrives as a float: 06405 -> '6405.0'.
    """
    text = str(value or '').strip()
    text = re.sub(r'\.0+$', '', text)
    digits = re.sub(r'\D', '', text)
    if not digits:
        return ''
    if len(digits) > 5:
        digits = digits[:5] if len(digits) != 9 else digits[:5]
    return digits.zfill(5)


def is_po_box(street: str) -> bool:
    """True only for a street that IS a PO Box.

    A PO Box in the *suite* line alongside a real street is not
    disqualifying -- see strip_po_box_from_unit.
    """
    return bool(PO_BOX_RE.search(str(street or '')))


def strip_po_box_from_unit(unit: str) -> str:
    """Remove a PO Box from a suite line, keeping any real unit designation.

    'P. O. Box 372'          -> ''            (nothing mailable left)
    'Suite 200'              -> 'Suite 200'   (untouched)
    'Suite 200, PO Box 12'   -> 'Suite 200'
    """
    text = str(unit or '')
    if not PO_BOX_RE.search(text):
        return re.sub(r'\s+', ' ', text).strip(' ,')
    # The pattern is an alternation, so it must be grouped before anything is
    # appended -- otherwise the trailing \d* binds only to the last branch and
    # the box number survives.
    cleaned = re.sub(r'(?:' + PO_BOX_RE.pattern + r')\s*#?\s*\d*',
                     ' ', text, flags=re.I)
    return re.sub(r'\s+', ' ', cleaned).strip(' ,#')


def clean_street(street: str) -> str:
    """Trim page junk swept into a street line.

    Footers glue labels and phone numbers to addresses:
    '7370 FAX 1-800-961-7379 Main Building 6393 Powers Avenue'.
    The real street is the LAST house-number-initiated chunk.
    """
    text = re.sub(r'\s+', ' ', str(street or '')).strip(' ,')
    if re.match(r'^P\.?\s?O\.?\s+Box', text, re.I):
        return text
    starts = [m.start() for m in
              re.finditer(r'\b\d{1,6}[A-Za-z]?\s+(?=[A-Za-z])', text)]
    for index in reversed(starts):
        candidate = text[index:].strip()
        tokens = candidate.split()
        if len(tokens) >= 3 or (len(tokens) == 2 and len(candidate) > 8):
            return candidate
    return text


def has_house_number(street: str) -> bool:
    """A mailable street starts with a number, or a spelled-out small number."""
    return bool(re.match(r'^\s*(\d|One\b|Two\b|Three\b)', str(street or ''), re.I))


def city_looks_truncated(city: str) -> bool:
    """Signature of a regex having eaten the city's first letter.

    'Waymart' -> 'aymart', 'San Diego' -> 'an Diego'.
    """
    text = str(city or '').strip()
    return bool(text) and (text[0].islower() or len(text) < 3)


@dataclass
class AddressCheck:
    """Outcome of validating one address. `ok` means mailable-shaped."""
    ok: bool
    confidence: str                       # high | medium | low
    problems: list[str] = field(default_factory=list)
    street: str = ''
    unit: str = ''
    city: str = ''
    state: str = ''
    zipcode: str = ''


def validate(street: str, city: str, state: str, zipcode: str,
             unit: str = '', *, source: str = 'supplied') -> AddressCheck:
    """Validate one address mechanically.

    Confirms internal consistency only. It cannot confirm that a delivery
    point exists -- that requires CASS, which is deliberately out of scope.
    """
    problems: list[str] = []

    street_clean = clean_street(street)
    unit_clean = str(unit or '').strip()
    city_clean = re.sub(r'\s+', ' ', str(city or '')).strip(' ,.')
    state_clean = normalize_state(state)
    zip_clean = normalize_zip(zipcode)

    if not street_clean:
        problems.append('street is empty')
    elif is_po_box(street_clean):
        problems.append('street is a PO Box')
    elif not has_house_number(street_clean):
        problems.append('street has no house number')

    if not city_clean:
        problems.append('city is empty')
    elif city_looks_truncated(city_clean):
        problems.append(f'city looks truncated: {city_clean!r}')

    if not state_clean:
        problems.append(f'state is not a USPS code: {state!r}')

    if not re.fullmatch(r'\d{5}', zip_clean):
        problems.append(f'ZIP is not 5 digits: {zipcode!r}')

    expected = zip_to_state(zip_clean) if zip_clean else None
    if expected and state_clean and expected != state_clean:
        problems.append(f'ZIP {zip_clean} belongs to {expected}, not {state_clean}')

    if problems:
        confidence = 'low'
    elif source in ('platform_record', 'verified'):
        confidence = 'high'
    elif expected is None:
        confidence = 'medium'
        problems.append(f'ZIP {zip_clean} outside mapped ranges - verify')
    else:
        confidence = 'medium' if source == 'parsed' else 'high'

    return AddressCheck(
        ok=not [p for p in problems if 'verify' not in p],
        confidence=confidence,
        problems=problems,
        street=street_clean,
        unit=unit_clean,
        city=city_clean,
        state=state_clean,
        zipcode=zip_clean,
    )


def parse_freeform(text: str) -> list[dict]:
    """Extract addresses from a block of text. Used by scraping sources."""
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for match in STREET_CITY_STATE_ZIP_RE.finditer(text or ''):
        state = normalize_state(match.group('state'))
        if not state:
            continue
        city = re.sub(r'\s+', ' ', match.group('city')).strip(' .,-')
        if len(city) < 2 or city.lower().replace(' ', '') in ('po', 'box'):
            continue
        street = clean_street(match.group('street'))
        key = (street.lower(), city.lower())
        if key in seen:
            continue
        seen.add(key)
        found.append({
            'street': street,
            'unit': re.sub(r'\s+', ' ', match.group('unit') or '').strip(' ,'),
            'city': city, 'state': state, 'zip': match.group('zip'),
            'method': 'street-anchored',
        })

    # ZIP-anchored fallback: catches streets with no recognised suffix
    # ("11099 Broadway", "33 South Sycamore") and units split across lines.
    for match in CITY_STATE_ZIP_RE.finditer(text or ''):
        state = normalize_state(match.group('state'))
        if not state:
            continue
        city = re.sub(r'\s+', ' ', match.group('city')).strip(' .,-')
        window = (text or '')[max(0, match.start() - 220):match.start()]
        lines = [ln for ln in window.split('\n') if ln.strip()]
        street, units = '', []
        for line in reversed(lines[-5:]):
            po = re.match(r'^\s*(P\.?\s?O\.?\s+Box\s+\d+)\s*$', line, re.I)
            if po:
                street = po.group(1)
                break
            house = re.match(r'^\s*(\d{1,6}[A-Za-z]?\s+[A-Za-z0-9].{2,58}?)\s*$', line)
            if house:
                street = clean_street(house.group(1))
                break
            unit_line = re.match(
                r'^\s*(?:suite|ste|unit|bldg|building|floor|fl|#|apt|pmb|room|rm)'
                r'\b\.?[A-Za-z0-9\-\s,#\.]{0,28}$', line, re.I)
            if unit_line and len(units) < 2:
                units.insert(0, re.sub(r'\s+', ' ', line).strip(' ,'))
                continue
            break
        if not street:
            continue
        key = (street.lower(), city.lower())
        if key in seen:
            continue
        seen.add(key)
        found.append({
            'street': street, 'unit': ', '.join(units), 'city': city,
            'state': state, 'zip': match.group('zip'), 'method': 'zip-anchored',
        })

    return found


def is_us_country(value: str) -> bool | None:
    """True/False for a recognised country value, None when blank/unknown.

    Never treat a country label as authoritative over a validated US address:
    exports routinely carry a person's nationality here rather than the
    address country.
    """
    text = str(value or '').strip().lower().rstrip('.')
    if not text:
        return None
    if text in US_COUNTRY_VALUES:
        return True
    return False
