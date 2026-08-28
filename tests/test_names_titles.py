"""Regression tests for name cleaning and contact ranking."""
import pytest

from engine import names, titles


class TestNameCleaning:
    @pytest.mark.parametrize('raw,clean,given', [
        ('Paul Sydlansky, CFP®', 'Paul Sydlansky', 'Paul'),
        ('Ira Ravitz, AIF®, CIMA®', 'Ira Ravitz', 'Ira'),
        ('Daniel Heyman, CFA, CPA/PFS', 'Daniel Heyman', 'Daniel'),
        ('Jeff Fishman, JD, PFP', 'Jeff Fishman', 'Jeff'),
        ('Christian Cordoba, CFP, RFC, CFS', 'Christian Cordoba', 'Christian'),
        ('William "David" Tobin', 'William David Tobin', 'William'),
        ('Eric T. Strong, CFP®', 'Eric T. Strong', 'Eric'),
    ])
    def test_credentials_after_a_comma(self, raw, clean, given):
        assert names.clean_name(raw) == clean
        assert names.first_name(raw) == given

    @pytest.mark.parametrize('raw,clean', [
        ('John P. Napolitano CFP', 'John P. Napolitano'),
        ('Alan R Mollot CLU', 'Alan R Mollot'),
        ('Joel Kaplowitz CFP', 'Joel Kaplowitz'),
    ])
    def test_credentials_with_no_comma(self, raw, clean):
        """A comma-split alone leaves these behind."""
        assert names.clean_name(raw) == clean

    def test_trailing_initial_keeps_its_period(self):
        assert names.clean_name('Keith A.') == 'Keith A.'
        assert names.first_name('Keith A.') == 'Keith'

    def test_incomplete_names_are_flagged_not_dropped(self):
        assert names.name_is_incomplete('Keith A.')
        assert not names.name_is_incomplete('Keith Anderson')


class TestLastFirstDetection:
    def test_credentials_export_is_not_mistaken_for_last_first(self):
        sample = ['Scott Shagrin, CFP', 'Ira Ravitz, AIF', 'Lisa West, ChFC']
        assert not names.looks_like_last_first(sample)

    def test_a_real_last_first_export_is_detected(self):
        """Guard: clean_name's comma rule must not be applied blindly."""
        sample = ['Shagrin, Scott', 'Ravitz, Ira', 'Westermark, Lisa']
        assert names.looks_like_last_first(sample)


class TestProfileUrls:
    def test_matching_slug_is_accepted(self):
        assert names.profile_url_matches(
            'https://www.linkedin.com/in/lance-kinsey-5020393b/',
            'Lance Kinsey') is True

    def test_colleague_slug_is_rejected(self):
        """A wrong profile is worse than none."""
        assert names.profile_url_matches(
            'https://www.linkedin.com/in/lance-kinsey-5020393b/',
            'Eric Pilas') is False

    def test_vanity_handle_is_not_called_a_mismatch(self):
        """'/in/fluentfinancial' is legitimately that person's own profile."""
        assert names.profile_url_matches(
            'https://www.linkedin.com/in/fluentfinancial/',
            'Mitch Kramer') is None

    def test_search_redirect_is_unwrapped(self):
        wrapped = ('https://www.google.com/url?sa=t&url=https://www.linkedin.com'
                   '/in/krishan-mehta-76958627&ved=abc')
        assert names.unwrap_redirect(wrapped).endswith(
            '/in/krishan-mehta-76958627')


class TestTitleRanking:
    def test_vice_president_is_not_president(self):
        """A substring match tied every CEO with a genuine VP of Sales."""
        vp = titles.score_title('Vice President of Sales', 'sales')
        ceo = titles.score_title('CEO', 'sales')
        assert vp.score > ceo.score

    def test_functional_owner_beats_general_executive(self):
        vp_sales = titles.score_title('VP of Sales', 'sales')
        coo = titles.score_title('COO', 'sales')
        marketing_manager = titles.score_title('Marketing Manager', 'sales')
        assert vp_sales.score > coo.score
        assert vp_sales.score > marketing_manager.score

    def test_owner_ranks_high_but_below_the_functional_head(self):
        owner = titles.score_title('Owner', 'sales')
        vp = titles.score_title('VP of Sales', 'sales')
        regional = titles.score_title('Regional Sales Manager', 'sales')
        assert vp.score > owner.score > regional.score

    def test_the_ladder_follows_the_declared_buyer(self):
        """Selling recruiting software makes HR the target, not sales."""
        family = titles.resolve_target_family('Head of HR')
        assert family == 'hr'
        hr_head = titles.score_title('VP of Human Resources', family)
        sales_head = titles.score_title('VP of Sales', family)
        assert hr_head.score > sales_head.score

    def test_wrong_geography_is_penalised(self):
        delta, note = titles.scope_adjustment(
            'Regional Sales Manager - Canada', 'TX', ['Canada'])
        assert delta < 0 and 'Canada' in note

    def test_region_matching_hq_is_rewarded(self):
        delta, note = titles.scope_adjustment(
            'Vice President of Sales - East Division', 'NC')
        assert delta > 0 and 'NC' in note

    def test_region_not_covering_hq_is_penalised(self):
        delta, _ = titles.scope_adjustment(
            'Senior Director of Sales - West', 'PA')
        assert delta < 0


class TestRankingKeepsRowsIntact:
    def test_the_winning_row_is_never_stitched_from_several_people(self):
        """groupby().first() returns the first non-null value PER COLUMN,
        producing a row where every field is real but the combination is
        fiction."""
        contacts = [
            {'name': 'Eric Pilas', 'title': 'VP Sales & Marketing',
             'linkedin': ''},
            {'name': 'Lance Kinsey', 'title': 'VP Sales - Industrial OEM',
             'linkedin': 'https://linkedin.com/in/lance-kinsey'},
        ]
        winner = titles.rank(contacts, 'VP of Sales')[0]
        assert winner['name'] == 'Eric Pilas'
        assert winner['linkedin'] == ''      # not Lance's URL

    def test_ranking_is_deterministic(self):
        contacts = [{'name': 'B Person', 'title': 'VP of Sales'},
                    {'name': 'A Person', 'title': 'VP of Sales'}]
        first = titles.rank(contacts, 'VP of Sales')
        second = titles.rank(list(reversed(contacts)), 'VP of Sales')
        assert [r['name'] for r in first] == [r['name'] for r in second]
