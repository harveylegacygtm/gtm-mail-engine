"""Regression tests for the merge check, config validation and suppression."""
import os
import tempfile

import pytest

from engine import config as config_mod
from engine import icp, render, suppression


class TestMergeCheck:
    def test_doubled_preposition_is_caught(self):
        """A template that already contains the word the variable supplies:
        '...clients in in New York'. Seen across an entire file."""
        rows = [{'city': 'New York'}]
        copy = {'body': 'more clients with 5M+ in assets in in {{city}}'}
        report = render.check(rows, copy)
        assert not report.ok
        assert any('doubled word' in i.problem for i in report.issues)

    def test_unfilled_token_is_caught(self):
        report = render.check([{'first_name': 'Mike'}],
                              {'headline': 'Hi {{first_name}}, {{missing}}'})
        assert not report.ok
        assert any('never filled' in i.problem for i in report.issues)

    def test_empty_variable_leaves_a_visible_gap(self):
        """'congrats on .' is what an unresolved variable prints."""
        report = render.check([{'growth': ''}],
                              {'body': 'Congrats on {{growth}}.'})
        assert not report.ok
        assert any('rendered empty' in i.problem for i in report.issues)

    def test_over_length_copy_is_caught(self):
        report = render.check(
            [{'company': 'A Very Long Company Name Indeed LLC'}],
            {'headline': 'Hello {{company}} welcome', 'max_chars': {'headline': 10}})
        assert not report.ok
        assert any('exceeds' in i.problem for i in report.issues)

    def test_clean_copy_passes(self):
        rows = [{'first_name': 'Mike', 'city': 'Austin'}]
        report = render.check(rows, {'headline': 'Hi {{first_name}} in {{city}}'})
        assert report.ok
        assert report.rendered[0]['headline'] == 'Hi Mike in Austin'

    def test_mostly_fallback_is_not_personalisation(self):
        rows = [{'growth': 'your growth'} for _ in range(10)]
        fallbacks = {i: ['growth'] for i in range(9)}
        report = render.check(rows, {'body': 'Nice {{growth}} this year'},
                              fallbacks)
        assert any('not personalising' in i.problem for i in report.issues)


class TestConfigValidation:
    def _write(self, text: str) -> str:
        handle = tempfile.NamedTemporaryFile('w', suffix='.yaml', delete=False,
                                             encoding='utf-8')
        handle.write(text)
        handle.close()
        return handle.name

    def test_optional_variable_without_a_fallback_is_rejected(self):
        """The rule that keeps blank holes off printed mail."""
        path = self._write(
            'campaign: t\n'
            'source: {mode: manual, file: ' + __file__ + '}\n'
            'variables:\n'
            '  - name: growth\n'
            '    method: web_search\n'
            '    question: any news?\n'
            '    required: false\n')
        with pytest.raises(config_mod.ConfigError, match='fallback'):
            config_mod.load(path)
        os.unlink(path)

    def test_copy_referencing_an_undefined_token_is_rejected(self):
        path = self._write(
            'campaign: t\n'
            'source: {mode: manual, file: ' + __file__ + '}\n'
            'copy:\n'
            '  headline: "Hi {{nonexistent_thing}}"\n')
        with pytest.raises(config_mod.ConfigError, match='nonexistent_thing'):
            config_mod.load(path)
        os.unlink(path)

    def test_missing_source_file_is_rejected_early(self):
        path = self._write(
            'campaign: t\n'
            'source: {mode: manual, file: ./nope-does-not-exist.csv}\n')
        with pytest.raises(config_mod.ConfigError, match='does not exist'):
            config_mod.load(path)
        os.unlink(path)

    def test_a_valid_campaign_loads(self):
        path = self._write(
            'campaign: valid\n'
            'source: {mode: manual, file: ' + __file__ + '}\n'
            'buyer: {role: VP of Sales}\n'
            'variables:\n'
            '  - name: first_name\n'
            '    method: derived\n'
            '    required: true\n'
            'copy:\n'
            '  headline: "Hi {{first_name}}"\n')
        campaign = config_mod.load(path)
        assert campaign.name == 'valid'
        assert campaign.buyer_role == 'VP of Sales'
        os.unlink(path)


class TestSuppression:
    def test_domain_blocks_everyone_at_that_company(self):
        rules = suppression.load({'domains': ['acme.com'], 'use_ledger': False})
        hit, why = rules.match({'email': 'anyone@acme.com'})
        assert hit and 'acme.com' in why

    def test_company_name_matching_ignores_entity_suffixes(self):
        rules = suppression.load({'companies': ['Acme Manufacturing Inc.'],
                                  'use_ledger': False})
        hit, _ = rules.match({'company': 'ACME MANUFACTURING, LLC'})
        assert hit

    def test_a_fuzzy_company_hit_says_so(self):
        """Over-matching has to be visible, not silent."""
        rules = suppression.load({'companies': ['Summit Financial'],
                                  'use_ledger': False})
        _, why = rules.match({'company': 'Summit Financial'})
        assert 'verify' in why.lower()

    def test_unrelated_rows_pass_through(self):
        rules = suppression.load({'domains': ['acme.com'], 'use_ledger': False})
        hit, _ = rules.match({'email': 'someone@different.com',
                              'company': 'Different Co'})
        assert not hit


class TestIcpGrading:
    def test_a_matching_icp_line_grades_a_with_evidence(self):
        result = icp.grade_company(
            keep_if=['contractors', 'installers'], drop_if=['OEM'],
            icp_text='Their ideal customers are HVAC contractors and installers.')
        assert result.grade == 'A'
        assert 'contractors' in result.evidence.lower()

    def test_product_signal_rescues_a_vague_icp(self):
        """'commercial and industrial entities' says nothing; the product does."""
        result = icp.grade_company(
            keep_if=['contractors'], drop_if=[],
            product_signals=['water heater', 'furnace'],
            icp_text='commercial and industrial entities',
            sells_text='manufactures high-efficiency water heaters')
        assert result.grade == 'B'

    def test_exclusion_terms_grade_c(self):
        result = icp.grade_company(
            keep_if=['contractors'], drop_if=['semiconductor', 'data center'],
            icp_text='Serves data center and semiconductor customers.')
        assert result.grade == 'C'
        assert result.evidence
