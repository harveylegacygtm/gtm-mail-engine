"""Rank contacts by "can this person authorise the purchase", not seniority.

The ladder is parameterised by the buyer role you declare in campaign.yaml.
Sell lead generation and the target is a sales leader; sell recruiting
software and it is an HR leader. The *principles* stay constant:

  - the functional owner of your problem outranks a general executive
  - at a small company the owner/president genuinely is the buyer
  - regional and territory roles carry a quota or a task, not a budget
  - a title scoped to the wrong geography or the wrong channel is the wrong
    person even at the right seniority
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Functional families a buyer role can map to. campaign.yaml says who buys;
# this decides which family gets the top of the ladder.
FAMILY_PATTERNS: dict[str, str] = {
    'sales': r'sales|business development|revenue|commercial|go.?to.?market|bd\b',
    'marketing': r'marketing|demand gen|growth|brand|communications',
    'operations': r'operations|supply chain|logistics|fulfilment|fulfillment',
    'finance': r'financ|accounting|controller|treasur',
    'hr': r'human resource|people|talent|recruit|hr\b',
    'technology': r'technolog|engineering|\bit\b|information|software|product',
    'facilities': r'facilit|maintenance|plant|property',
    'legal': r'legal|counsel|compliance|regulatory',
}

_SENIORITY = [
    (r'\bchief\b|\bc[a-z]o\b(?<!\bcfo\b)', 95, 'C-level owner of this function'),
    (r'exec\w*\.?\s+vice.?president|\bevp\b|senior vice.?president|\bsvp\b',
     92, 'EVP/SVP over this function'),
    (r'vice.?president|\bvp\b', 90, 'VP-level owner of this function'),
    (r'\bhead of\b|general manager|\bgm\b', 80, 'Heads this function'),
    (r'director', 76, 'Director-level owner of this function'),
    (r'\bmanager\b|\blead\b', 55, 'Manager level'),
]

_OWNER = re.compile(
    r'(?<!vice )(?<!vice-)\bpresident\b|\bfounder\b|\bowner\b|\bceo\b|'
    r'chief executive|proprietor|managing (director|partner)|\bprincipal\b|'
    r'managing member', re.I)

_GENERIC_EXEC = re.compile(r'\bcoo\b|chief operating|\bcfo\b|\bcto\b|\bcio\b', re.I)

# Bare compass words matter as much as the -ern forms: real titles say
# "VP of Sales - East Division" and "Senior Director of Sales - West".
_FIELD_SCOPE = re.compile(
    r'\b(regional|territory|district|area|'
    r'west|east|north|south|western|eastern|northern|southern|'
    r'midwest|northeast|southeast|southwest|northwest|pacific|mountain|'
    r'central)\b', re.I)

US_REGIONS: dict[str, set[str]] = {
    'northeast': {'ME', 'NH', 'VT', 'MA', 'RI', 'CT', 'NY', 'NJ', 'PA'},
    'east': {'ME', 'NH', 'VT', 'MA', 'RI', 'CT', 'NY', 'NJ', 'PA', 'MD', 'DE',
             'VA', 'NC', 'SC', 'GA', 'FL', 'WV', 'DC'},
    'southeast': {'VA', 'NC', 'SC', 'GA', 'FL', 'AL', 'MS', 'TN', 'KY', 'WV',
                  'AR', 'LA'},
    'south': {'TX', 'OK', 'AR', 'LA', 'MS', 'AL', 'TN', 'KY', 'GA', 'FL',
              'SC', 'NC', 'VA'},
    'midwest': {'OH', 'IN', 'IL', 'MI', 'WI', 'MN', 'IA', 'MO', 'ND', 'SD',
                'NE', 'KS'},
    'central': {'OH', 'IN', 'IL', 'MI', 'WI', 'MN', 'IA', 'MO', 'ND', 'SD',
                'NE', 'KS', 'TX', 'OK'},
    'southwest': {'TX', 'OK', 'NM', 'AZ', 'NV', 'CA', 'UT', 'CO'},
    'west': {'CA', 'OR', 'WA', 'NV', 'AZ', 'ID', 'UT', 'MT', 'WY', 'CO',
             'NM', 'AK', 'HI'},
    'northwest': {'WA', 'OR', 'ID', 'MT', 'AK'},
    'mountain': {'CO', 'UT', 'WY', 'MT', 'ID', 'NV', 'NM', 'AZ'},
    'pacific': {'CA', 'OR', 'WA', 'AK', 'HI'},
}


@dataclass
class TitleScore:
    score: int
    family: str
    reason: str


def resolve_target_family(buyer_role: str) -> str:
    """Map the declared buyer role onto a functional family."""
    text = str(buyer_role or '').lower()
    for family, pattern in FAMILY_PATTERNS.items():
        if re.search(pattern, text):
            return family
    return 'sales'


def score_title(title: str, target_family: str = 'sales') -> TitleScore:
    """Score one job title against the family that buys what you sell."""
    text = re.sub(r'\s+', ' ', str(title or '')).strip().lower()
    if not text:
        return TitleScore(0, 'unknown', 'no title given')

    target_pattern = FAMILY_PATTERNS.get(target_family, FAMILY_PATTERNS['sales'])
    in_target = bool(re.search(target_pattern, text))

    other_family = ''
    for family, pattern in FAMILY_PATTERNS.items():
        if family != target_family and re.search(pattern, text):
            other_family = family
            break

    if in_target:
        for pattern, score, reason in _SENIORITY:
            if re.search(pattern, text):
                return TitleScore(score, target_family, reason)
        return TitleScore(50, target_family, 'in the buying function, level unclear')

    if _OWNER.search(text):
        # At an owner-operated business this person signs off directly, but a
        # true functional head outranks them for a functional purchase.
        return TitleScore(82, 'owner',
                          'Owner/President - signs off directly at this size')

    if _GENERIC_EXEC.search(text):
        return TitleScore(44, 'exec', 'general executive, not the function owner')

    if other_family:
        for pattern, score, _ in _SENIORITY:
            if re.search(pattern, text):
                return TitleScore(max(20, score - 45), other_family,
                                  f'senior, but in {other_family} not {target_family}')
        return TitleScore(20, other_family, f'{other_family} function')

    for pattern, score, reason in _SENIORITY:
        if re.search(pattern, text):
            return TitleScore(max(30, score - 20), 'unknown',
                              f'{reason}, function unstated')
    return TitleScore(35, 'unknown', 'unclassified title')


def scope_adjustment(title: str, hq_state: str = '',
                     penalize_scope: list[str] | None = None
                     ) -> tuple[int, str]:
    """Adjust for geography and channel named in the title itself.

    With person-level data usually unavailable, the region in someone's own
    title is the most widely available signal for "are they near this office".
    """
    text = str(title or '')
    state = str(hq_state or '').upper()

    for term in (penalize_scope or []):
        if re.search(r'\b' + re.escape(str(term)) + r'\b', text, re.I):
            return -25, f'title scoped to {term}, which this campaign excludes'

    if _FIELD_SCOPE.search(text):
        for region, states in US_REGIONS.items():
            if re.search(r'\b' + region + r'\b', text, re.I):
                if state and state in states:
                    return 6, f'title region ({region}) covers HQ state {state}'
                if state:
                    return -8, f'title region ({region}) does not cover HQ state {state}'
        return -6, 'field/territory scope - limited budget authority'

    return 0, ''


def rank(contacts: list[dict], buyer_role: str, hq_state: str = '',
         penalize_scope: list[str] | None = None) -> list[dict]:
    """Score and sort contacts at one company, best buyer first.

    Returns copies carrying fit_score and fit_reason. Sorting is fully
    deterministic -- name is the final tiebreak -- so the same input always
    produces the same pick.
    """
    family = resolve_target_family(buyer_role)
    scored = []
    for contact in contacts:
        base = score_title(contact.get('title', ''), family)
        delta, note = scope_adjustment(contact.get('title', ''), hq_state,
                                       penalize_scope)
        row = dict(contact)
        row['fit_score'] = base.score + delta
        row['fit_family'] = base.family
        row['fit_reason'] = base.reason + (f'; {note}' if note else '')
        scored.append(row)

    scored.sort(key=lambda r: (-r['fit_score'], str(r.get('name', ''))))
    return scored
