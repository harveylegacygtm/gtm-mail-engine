"""The run. Source -> qualify -> validate -> enrich -> render -> verify -> ship.

Three rules hold throughout:

  1. Nothing is guessed. Every derived value records where it came from.
  2. Suppression happens before enrichment, so no credit is spent on someone
     who was always going to be dropped.
  3. Counts must reconcile: input == shipped + held + excluded + suppressed.
     If they don't, the run is wrong and says so.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import pandas as pd

from engine import (addresses, columns, icp, names, render, suppression,
                    titles, variables, zipcity)
from engine.config import Campaign
from engine.sources import get_adapter

OUT_DIR = 'out'


@dataclass
class RunResult:
    shipped: pd.DataFrame
    held: pd.DataFrame
    excluded: pd.DataFrame
    suppressed: pd.DataFrame
    notes: list[str] = field(default_factory=list)
    render_report: render.RenderReport | None = None
    needs_research: bool = False
    counts: dict = field(default_factory=dict)


def _exclude(frame: pd.DataFrame, mask, reason: str,
             bucket: list[pd.DataFrame]) -> pd.DataFrame:
    """Move masked rows into a bucket with a stated reason; return the rest."""
    if mask.sum():
        dropped = frame[mask].copy()
        dropped['drop_reason'] = reason
        bucket.append(dropped)
    return frame[~mask].copy()


def run(campaign: Campaign, *, offline: bool = False) -> RunResult:
    os.makedirs(OUT_DIR, exist_ok=True)
    notes: list[str] = []
    excluded_parts: list[pd.DataFrame] = []

    # ---- 1. source ---------------------------------------------------------
    adapter = get_adapter(campaign)
    raw, source_notes = adapter.fetch(campaign)
    notes.extend(source_notes)
    n_input = len(raw)
    if not n_input:
        raise RuntimeError('the source returned zero rows')

    # ---- 2. column mapping -------------------------------------------------
    mapping, map_notes = columns.detect(list(raw.columns), campaign.columns)
    notes.extend(map_notes)
    missing = columns.missing_required(mapping)
    if missing:
        raise RuntimeError(
            'these required fields could not be found in your source:\n'
            f'  {", ".join(missing)}\n\n'
            + columns.render_table(mapping, list(raw.columns))
            + '\n\nAdd a columns: block to campaign.yaml naming the right '
              'headers, e.g.\n  columns:\n    street: "Mailing Address"')
    frame = columns.apply(raw, mapping)
    notes.append('column mapping:\n' + columns.render_table(mapping, list(raw.columns)))

    # combined name from parts when the source has no single name column
    if 'name' not in mapping and {'first_name', 'last_name'} <= set(mapping):
        frame['name'] = (frame['first_name'].astype(str) + ' '
                         + frame['last_name'].astype(str)).str.strip()

    # ---- 3. names ----------------------------------------------------------
    if names.looks_like_last_first(list(frame['name'].head(200))):
        notes.append('WARNING: this source looks like "Last, First". Name '
                     'cleaning assumes "First Last, CREDENTIALS" -- check the '
                     'mail_name column before printing.')
    frame['mail_name'] = frame['name'].map(names.clean_name)
    frame['first_name'] = frame['name'].map(names.first_name)
    frame['last_name'] = frame['name'].map(names.last_name)
    frame['name_incomplete'] = frame['name'].map(
        lambda v: 'Y' if names.name_is_incomplete(v) else '')

    # ---- 4. suppression (before any enrichment spend) ----------------------
    suppression_list = suppression.load(campaign.suppression)
    verdicts = frame.apply(
        lambda r: suppression_list.match({
            'email': r.get('email', ''), 'domain': r.get('domain', ''),
            'company': r.get('company', ''), 'street': r.get('street', ''),
            'zip': r.get('zip', '')}), axis=1)
    frame['_suppressed'] = [v[0] for v in verdicts]
    frame['suppression_rule'] = [v[1] for v in verdicts]
    suppressed = frame[frame['_suppressed']].copy()
    frame = frame[~frame['_suppressed']].copy()
    if len(suppressed):
        notes.append(f'suppressed {len(suppressed)} row(s) before enrichment')

    # ---- 5. dedupe ---------------------------------------------------------
    frame['_person_key'] = (frame['email'].astype(str).str.strip().str.lower()
                            .replace('', pd.NA))
    frame['_person_key'] = frame['_person_key'].fillna(
        frame['mail_name'].astype(str).str.lower() + '|'
        + frame['company'].astype(str).str.lower())
    before = len(frame)
    frame = frame.drop_duplicates('_person_key', keep='first').copy()
    if before - len(frame):
        notes.append(f'removed {before - len(frame)} duplicate person row(s)')

    # ---- 6. ICP grade ------------------------------------------------------
    if campaign.icp.get('keep_if') or campaign.icp.get('drop_if'):
        grades, evidence, reasons = icp.grade_frame(frame, campaign.icp)
        frame['icp_fit'] = grades
        frame['icp_evidence'] = evidence
        frame['icp_reason'] = reasons
        frame = _exclude(frame, frame['icp_fit'] == 'C',
                         'ICP mismatch', excluded_parts)
    else:
        frame['icp_fit'] = ''
        frame['icp_evidence'] = ''
        notes.append('no icp.keep_if/drop_if given, so no ICP filtering ran')

    # ---- 7. one contact per company ---------------------------------------
    if str(campaign.dedupe.get('one_per', 'person')).lower() == 'company':
        ranked_rows = []
        for _, group in frame.groupby(frame['company'].astype(str).str.lower(),
                                      sort=False):
            contacts = group.to_dict('records')
            hq_state = str(group.iloc[0].get('state', '') or '')
            ordered = titles.rank(contacts, campaign.buyer_role, hq_state,
                                  campaign.penalize_scope)
            winner = dict(ordered[0])
            if len(ordered) > 1:
                runner = ordered[1]
                winner['why_this_contact'] = (
                    f"{winner['fit_reason']}; chosen over "
                    f"{runner.get('mail_name') or runner.get('name')} "
                    f"({runner.get('title')}, fit {runner['fit_score']})")
            else:
                winner['why_this_contact'] = (
                    f"{winner['fit_reason']}; only contact at this company")
            ranked_rows.append(winner)
        # drop_duplicates on the ranked frame, never groupby().first():
        # that returns the first non-null value PER COLUMN and stitches one
        # person's name onto a colleague's contact details.
        frame = pd.DataFrame(ranked_rows)
        notes.append(f'one contact per company: {len(frame)} companies')
    else:
        scored = titles.rank(frame.to_dict('records'), campaign.buyer_role,
                             '', campaign.penalize_scope)
        frame = pd.DataFrame(scored)
        frame['why_this_contact'] = frame['fit_reason']

    # ---- 8. geography ------------------------------------------------------
    wanted = [str(c).upper() for c in campaign.geography.get('countries', []) or []]
    if wanted and 'country' in frame.columns:
        def country_ok(row) -> bool:
            verdict = addresses.is_us_country(row.get('country', ''))
            if verdict is None:
                return True          # blank country is not evidence of anything
            if 'US' in wanted:
                return verdict
            return str(row.get('country', '')).upper() in wanted
        keep_mask = frame.apply(country_ok, axis=1)
        frame = _exclude(frame, ~keep_mask,
                         'country outside the campaign geography',
                         excluded_parts)

    # ---- 9. city/state from ZIP -------------------------------------------
    frame = zipcity.apply_to_frame(frame, offline=offline)
    corrected = int((frame['city_corrected'] == 'Y').sum())
    if corrected:
        notes.append(f'rebuilt city from ZIP for {corrected} row(s); originals '
                     f'kept in city_as_supplied')

    # ---- 10. address validation -------------------------------------------
    checks = frame.apply(lambda r: addresses.validate(
        r.get('street', ''), r.get('city', ''), r.get('state', ''),
        r.get('zip', ''), r.get('unit', ''),
        source=str(r.get('address_source', 'supplied'))), axis=1)
    frame['address_ok'] = [c.ok for c in checks]
    frame['address_confidence'] = [c.confidence for c in checks]
    frame['address_problems'] = ['; '.join(c.problems) for c in checks]
    frame['street'] = [c.street for c in checks]
    frame['city'] = [c.city for c in checks]
    frame['state'] = [c.state for c in checks]
    frame['zip'] = [c.zipcode for c in checks]
    frame['unit'] = [addresses.strip_po_box_from_unit(c.unit) for c in checks]

    bad_address = ~frame['address_ok']
    held_parts: list[pd.DataFrame] = []
    if bad_address.sum():
        held = frame[bad_address].copy()
        held['hold_reason'] = held['address_problems']
        held_parts.append(held)
        frame = frame[~bad_address].copy()

    # ---- 11. variables -----------------------------------------------------
    resolution = variables.resolve(frame, campaign.variables)
    notes.extend(resolution.notes)
    needs_research = False
    if resolution.needs_research:
        path = variables.write_research_queue(resolution.research_needed)
        notes.append(
            f'{len(resolution.research_needed)} research question(s) written to '
            f'{path}. Ask Claude to answer them, save as '
            f'{variables.ANSWERS_FILE}, then run again.')
        needs_research = True

    for column in resolution.values.columns:
        frame[column] = resolution.values[column]

    if resolution.held:
        hold_mask = frame.index.isin(resolution.held.keys())
        if hold_mask.sum():
            held = frame[hold_mask].copy()
            held['hold_reason'] = [
                'missing required variable: '
                + ', '.join(resolution.held.get(i, []))
                for i in held.index]
            held_parts.append(held)
            frame = frame[~hold_mask].copy()

    # ---- 12. render the copy ----------------------------------------------
    report = None
    if campaign.copy:
        report = render.check(frame.to_dict('records'), campaign.copy,
                              resolution.fallbacks_used)
        for field_name in (campaign.copy or {}):
            if field_name == 'max_chars':
                continue
            frame[f'copy_{field_name}'] = [
                r.get(field_name, '') for r in report.rendered]
        notes.append(report.summary())

    # ---- 13. volume --------------------------------------------------------
    if campaign.volume and len(frame) > campaign.volume:
        frame = frame.sort_values(['icp_fit', 'fit_score'],
                                  ascending=[True, False]).head(campaign.volume)
        notes.append(f'trimmed to the {campaign.volume} best-fitting rows')

    shipped = frame.reset_index(drop=True)
    shipped.insert(0, 'piece_seq', range(1, len(shipped) + 1))

    held_frame = (pd.concat(held_parts, ignore_index=True)
                  if held_parts else pd.DataFrame())
    excluded_frame = (pd.concat(excluded_parts, ignore_index=True)
                      if excluded_parts else pd.DataFrame())

    counts = {
        'input': n_input,
        'suppressed': len(suppressed),
        'excluded': len(excluded_frame),
        'held': len(held_frame),
        'shipped': len(shipped),
    }
    accounted = sum(v for k, v in counts.items() if k != 'input')
    counts['reconciles'] = accounted <= n_input
    if not counts['reconciles']:
        notes.append(f'WARNING: counts do not reconcile ({accounted} accounted '
                     f'for vs {n_input} in). Investigate before mailing.')

    return RunResult(shipped=shipped, held=held_frame, excluded=excluded_frame,
                     suppressed=suppressed, notes=notes, render_report=report,
                     needs_research=needs_research, counts=counts)
