"""End-to-end run against a synthetic export.

The fixture deliberately contains the shapes that break naive pipelines:
credentials in names, a spelled-out state, a PO Box, a leading-zero ZIP, two
contacts at one company, a Canada-scoped title, a non-US row, an ICP mismatch
and a suppressed company.
"""
import os
import tempfile

import pytest

from engine import config as config_mod
from engine import pipeline, verify as verify_mod

FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures',
                       'sample_export.csv')

CAMPAIGN = """
campaign: fixture-run
volume: 50

icp:
  keep_if: [contractors, installers, plumbing, distributor]
  drop_if: [OEM, semiconductor]

buyer:
  role: VP of Sales
  penalize_scope: [Canada]

geography:
  countries: [US]

source:
  mode: manual
  file: {fixture}

dedupe:
  one_per: company

suppression:
  domains: [summitfinancial.test]
  use_ledger: false

variables:
  - name: first_name
    method: derived
    required: true
  - name: city
    method: derived_from_zip
    required: true

copy:
  headline: "{{{{first_name}}}}, a note for {{{{company}}}} in {{{{city}}}}"
"""


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    workdir = tmp_path_factory.mktemp('run')
    original = os.getcwd()
    os.chdir(workdir)
    try:
        path = workdir / 'campaign.yaml'
        path.write_text(CAMPAIGN.format(fixture=FIXTURE.replace('\\', '/')),
                        encoding='utf-8')
        campaign = config_mod.load(str(path))
        yield pipeline.run(campaign, offline=True)
    finally:
        os.chdir(original)


class TestEndToEnd:
    def test_it_produces_a_list(self, result):
        assert len(result.shipped) > 0

    def test_counts_reconcile(self, result):
        counts = result.counts
        accounted = (counts['shipped'] + counts['held']
                     + counts['excluded'] + counts['suppressed'])
        assert accounted <= counts['input']
        assert counts['reconciles']

    def test_suppressed_company_never_ships(self, result):
        assert 'Summit Financial Group' not in set(result.shipped['company'])
        assert len(result.suppressed) == 1

    def test_non_us_row_is_excluded(self, result):
        assert 'Ostwind GmbH' not in set(result.shipped['company'])

    def test_icp_mismatch_is_excluded(self, result):
        """Harborview sells to OEM semiconductor makers."""
        assert 'Harborview Metals' not in set(result.shipped['company'])

    def test_po_box_row_is_not_shipped(self, result):
        """Lakeshore has only a PO Box, so it is held rather than mailed."""
        assert 'Lakeshore Ducting' not in set(result.shipped['company'])

    def test_one_contact_per_company(self, result):
        companies = result.shipped['company'].str.lower()
        assert companies.nunique() == len(companies)

    def test_the_right_contact_wins(self, result):
        """VP of Sales beats a COO at the same company."""
        row = result.shipped[result.shipped['company'] == 'Northwind Systems']
        assert len(row) == 1
        assert 'Dana' in row.iloc[0]['mail_name']

    def test_canada_scoped_title_loses_to_the_owner(self, result):
        row = result.shipped[result.shipped['company'] == 'Cascade Air Supply']
        assert row.iloc[0]['mail_name'] == 'Priya Raman'

    def test_credentials_are_stripped(self, result):
        assert 'Dana Whitfield' in set(result.shipped['mail_name'])
        assert not any('CFP' in n for n in result.shipped['mail_name'])

    def test_spelled_out_state_is_normalised(self, result):
        row = result.shipped[result.shipped['company'] == 'Cascade Air Supply']
        assert row.iloc[0]['state'] == 'CA'

    def test_leading_zero_zip_survives(self, result):
        row = result.shipped[result.shipped['company'] == 'Beacon Hydronics']
        assert row.iloc[0]['zip'] == '06405'

    def test_copy_renders_without_holes(self, result):
        assert result.render_report is not None
        assert result.render_report.ok, result.render_report.summary()
        for rendered in result.render_report.rendered:
            assert '{{' not in rendered['headline']

    def test_every_drop_states_a_reason(self, result):
        if not result.excluded.empty:
            assert result.excluded['drop_reason'].astype(bool).all()
        if not result.held.empty:
            assert result.held['hold_reason'].astype(bool).all()
        if not result.suppressed.empty:
            assert result.suppressed['suppression_rule'].astype(bool).all()

    def test_the_verification_suite_passes(self, result):
        report = verify_mod.verify(result.shipped, result.counts)
        assert report.ok, report.render()
