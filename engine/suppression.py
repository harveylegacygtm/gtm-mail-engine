"""Do-not-mail matching, plus the ledger of everyone already mailed.

Two layers:

  yours   - customers, opt-outs, competitors, live pipeline, partner accounts
  ours    - ledger/mailed.csv, written after every run

Suppression runs BEFORE enrichment, so you never spend an API credit or a web
search resolving variables for someone you were always going to drop.

Every drop records the rule that caught it. Fuzzy company matching will
occasionally over-match ("Summit Financial" vs "Summit Financial Group"), and
that has to be visible rather than silent.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

_ENTITY_SUFFIX = re.compile(
    r'\b(inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|'
    r'plc|gmbh|sa|nv|bv|pty|group|holdings|partners|lp|llp|pc|pa)\b\.?', re.I)


def norm_email(value: str) -> str:
    return str(value or '').strip().lower()


def norm_domain(value: str) -> str:
    text = str(value or '').strip().lower()
    text = re.sub(r'^https?://', '', text)
    text = re.sub(r'^www\.', '', text)
    return text.split('/')[0].strip()


def domain_of_email(value: str) -> str:
    email = norm_email(value)
    return email.split('@')[-1] if '@' in email else ''


def norm_company(value: str) -> str:
    """Lowercase, strip punctuation and entity suffixes, collapse spaces."""
    text = str(value or '').lower()
    text = _ENTITY_SUFFIX.sub(' ', text)
    text = re.sub(r'[^a-z0-9 ]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def norm_address(street: str, zipcode: str) -> str:
    street_key = re.sub(r'[^a-z0-9]', '', str(street or '').lower())
    zip_key = re.sub(r'\D', '', str(zipcode or ''))[:5]
    return f'{street_key}|{zip_key}' if street_key and zip_key else ''


@dataclass
class SuppressionList:
    emails: set[str]
    domains: set[str]
    companies: set[str]
    addresses: set[str]
    sources: dict[str, str]        # key -> where it came from

    def match(self, row: dict) -> tuple[bool, str]:
        """-> (suppressed, rule). Most precise rule wins, so the report is useful."""
        email = norm_email(row.get('email', ''))
        if email and email in self.emails:
            return True, f'email in {self.sources.get(email, "suppression list")}'

        domain = norm_domain(row.get('domain', '')) or domain_of_email(email)
        if domain and domain in self.domains:
            return True, f'domain {domain} in {self.sources.get(domain, "suppression list")}'

        company = norm_company(row.get('company', ''))
        if company and company in self.companies:
            return True, (f'company name matched {self.sources.get(company, "suppression list")}'
                          f' (fuzzy - verify if unexpected)')

        address = norm_address(row.get('street', ''), row.get('zip', ''))
        if address and address in self.addresses:
            return True, f'address in {self.sources.get(address, "suppression list")}'

        return False, ''


def _read_any_csv(path: str) -> list[dict]:
    with open(path, newline='', encoding='utf-8-sig') as handle:
        return list(csv.DictReader(handle))


def load(config: dict, ledger_path: str = 'ledger/mailed.csv') -> SuppressionList:
    """Build the suppression list from config plus, optionally, the ledger."""
    emails: set[str] = set()
    domains: set[str] = set()
    companies: set[str] = set()
    addresses: set[str] = set()
    sources: dict[str, str] = {}

    def remember(key: str, where: str) -> None:
        if key:
            sources.setdefault(key, where)

    for value in config.get('emails', []) or []:
        key = norm_email(value)
        emails.add(key)
        remember(key, 'campaign.yaml')
    for value in config.get('domains', []) or []:
        key = norm_domain(value)
        domains.add(key)
        remember(key, 'campaign.yaml')
    for value in config.get('companies', []) or []:
        key = norm_company(value)
        companies.add(key)
        remember(key, 'campaign.yaml')

    from engine import columns as columns_mod

    for path in config.get('files', []) or []:
        if not os.path.exists(path):
            raise FileNotFoundError(f'suppression file not found: {path}')
        rows = _read_any_csv(path)
        if not rows:
            continue
        mapping, _ = columns_mod.detect(list(rows[0].keys()))
        label = os.path.basename(path)
        for row in rows:
            def get(field: str) -> str:
                source = mapping.get(field)
                return row.get(source, '') if source else ''
            key = norm_email(get('email'))
            if key:
                emails.add(key)
                remember(key, label)
            key = norm_domain(get('domain'))
            if key:
                domains.add(key)
                remember(key, label)
            key = norm_company(get('company'))
            if key:
                companies.add(key)
                remember(key, label)
            key = norm_address(get('street'), get('zip'))
            if key:
                addresses.add(key)
                remember(key, label)

    if config.get('use_ledger', True) and os.path.exists(ledger_path):
        cooldown = int(config.get('cooldown_days', 0) or 0)
        cutoff = date.today() - timedelta(days=cooldown) if cooldown else None
        for row in _read_any_csv(ledger_path):
            if cutoff:
                try:
                    mailed_on = datetime.strptime(
                        row.get('mailed_on', '')[:10], '%Y-%m-%d').date()
                except ValueError:
                    mailed_on = None
                if mailed_on and mailed_on < cutoff:
                    continue        # old enough to mail again
            label = f'previously mailed ({row.get("campaign", "earlier run")})'
            key = norm_email(row.get('email', ''))
            if key:
                emails.add(key)
                remember(key, label)
            key = norm_address(row.get('street', ''), row.get('zip', ''))
            if key:
                addresses.add(key)
                remember(key, label)

    return SuppressionList(emails, domains, companies, addresses, sources)


def append_to_ledger(rows: list[dict], campaign: str,
                     ledger_path: str = 'ledger/mailed.csv') -> int:
    """Record a shipped run so the next campaign does not repeat it."""
    os.makedirs(os.path.dirname(ledger_path) or '.', exist_ok=True)
    exists = os.path.exists(ledger_path)
    fields = ['mailed_on', 'campaign', 'name', 'company', 'email',
              'street', 'city', 'state', 'zip']
    today = date.today().isoformat()
    with open(ledger_path, 'a', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        if not exists:
            writer.writeheader()
        for row in rows:
            writer.writerow({
                'mailed_on': today,
                'campaign': campaign,
                'name': row.get('name', ''),
                'company': row.get('company', ''),
                'email': row.get('email', ''),
                'street': row.get('street', ''),
                'city': row.get('city', ''),
                'state': row.get('state', ''),
                'zip': row.get('zip', ''),
            })
    return len(rows)
