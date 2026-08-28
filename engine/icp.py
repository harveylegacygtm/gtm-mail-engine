"""Grade a company against your ICP, and always show the evidence.

Two lessons are baked in:

1. Stated ICP text in exports is frequently vague ("commercial and industrial
   entities"). Judging on the stated description alone drops good companies.
   What the company *sells* is often the stronger signal.

2. A grade with no evidence cannot be argued with. Every grade returned here
   quotes the phrase that produced it, so you can overrule it in seconds.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class IcpGrade:
    grade: str          # A | B | C
    evidence: str       # the phrase that decided it
    reason: str         # why that phrase mattered


def _phrase_around(pattern: re.Pattern, text: str, width: int = 110) -> str:
    match = pattern.search(text or '')
    if not match:
        return ''
    start = max(0, match.start() - 34)
    fragment = text[start:match.end() + width - 34]
    return ('...' if start else '') + re.sub(r'\s+', ' ', fragment).strip()


def _build(terms: list[str]) -> re.Pattern | None:
    cleaned = [re.escape(str(t).strip()) for t in (terms or []) if str(t).strip()]
    if not cleaned:
        return None
    return re.compile('|'.join(cleaned), re.I)


def grade_company(*, keep_if: list[str], drop_if: list[str],
                  icp_text: str = '', sells_text: str = '',
                  company_name: str = '',
                  product_signals: list[str] | None = None) -> IcpGrade:
    """Grade one company.

    A = a keep_if term appears in how they describe who they serve
    B = a keep_if term appears elsewhere, or the product itself implies the
        channel you are targeting
    C = only drop_if terms, or no signal at all
    """
    icp_text = str(icp_text or '')
    sells_text = str(sells_text or '')
    haystack = f'{icp_text} || {sells_text} || {company_name or ""}'

    keep = _build(keep_if)
    drop = _build(drop_if)
    products = _build(product_signals or [])

    if keep:
        in_icp = _phrase_around(keep, icp_text)
        if in_icp:
            return IcpGrade('A', in_icp,
                            'their stated customer matches your target')
        anywhere = _phrase_around(keep, haystack)
        if anywhere:
            return IcpGrade('B', anywhere,
                            'target customer named outside the ICP line')

    if products:
        product_hit = _phrase_around(products, haystack)
        if product_hit:
            drop_hit = _phrase_around(drop, haystack) if drop else ''
            if drop_hit and not products.search(icp_text):
                return IcpGrade('C', drop_hit,
                                'right product, but stated ICP points elsewhere')
            return IcpGrade('B', product_hit,
                            'product reaches your target through the usual channel')

    if drop:
        drop_hit = _phrase_around(drop, haystack)
        if drop_hit:
            return IcpGrade('C', drop_hit, 'matches an exclusion term')

    return IcpGrade('C', re.sub(r'\s+', ' ', icp_text)[:110],
                    'no signal for your target customer')


def grade_frame(frame, config) -> tuple[list[str], list[str], list[str]]:
    """Grade a DataFrame. Returns (grades, evidence, reasons) aligned to rows."""
    keep = config.get('keep_if', []) or []
    drop = config.get('drop_if', []) or []
    products = config.get('product_signals', []) or []

    grades, evidence, reasons = [], [], []
    for _, row in frame.iterrows():
        result = grade_company(
            keep_if=keep, drop_if=drop, product_signals=products,
            icp_text=row.get('icp_text', '') or '',
            sells_text=row.get('description', '') or '',
            company_name=row.get('company', '') or '',
        )
        grades.append(result.grade)
        evidence.append(result.evidence)
        reasons.append(result.reason)
    return grades, evidence, reasons
