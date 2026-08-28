"""Regression tests for address handling.

Every case here is a real defect that produced plausible-looking wrong output
on a real list. None announced itself as an error; all of them would have
printed.
"""
import pytest

from engine import addresses


class TestDirectionalSuffix:
    """A directional must be a standalone token, not the city's first letter."""

    @pytest.mark.parametrize('text,city', [
        ('30 Gross Brothers Way, Waymart, PA 18472', 'Waymart'),
        ('7243 Miller Drive, Warren, MI 48092', 'Warren'),
        ('9305 Lightwave Ave., San Diego, CA 92123', 'San Diego'),
        ('1455 Brummel Avenue, Elk Grove Village, IL 60007', 'Elk Grove Village'),
        ('7313 William Barry Blvd., North Syracuse, NY 13212', 'North Syracuse'),
        ('709 E. Sycamore St., Evansville, IN 47713', 'Evansville'),
    ])
    def test_city_keeps_its_first_letter(self, text, city):
        found = addresses.parse_freeform(text)
        assert found, f'no address parsed from {text!r}'
        assert found[0]['city'] == city

    def test_truncation_detector_catches_the_symptom(self):
        assert addresses.city_looks_truncated('aymart')
        assert addresses.city_looks_truncated('an Diego')
        assert not addresses.city_looks_truncated('Waymart')


class TestStateNames:
    def test_spelled_out_state_is_matched(self):
        found = addresses.parse_freeform(
            'Mars Air Systems\n14716 South Broadway\nGardena, California 90248')
        assert found
        assert found[0]['state'] == 'CA'
        assert found[0]['city'] == 'Gardena'

    def test_normalize_state_forms(self):
        assert addresses.normalize_state('california') == 'CA'
        assert addresses.normalize_state('CA') == 'CA'
        assert addresses.normalize_state('Ca.') == 'CA'
        assert addresses.normalize_state('Nowhere') == ''


class TestZipToState:
    def test_northern_virginia_is_not_dc(self):
        """201 is Dulles/Gainesville/Leesburg. Mapping it to DC silently
        rejected valid NoVA addresses as bad parses."""
        assert addresses.zip_to_state('20155') == 'VA'
        assert addresses.zip_to_state('20001') == 'DC'

    @pytest.mark.parametrize('zipcode,state', [
        ('17601', 'PA'), ('60706', 'IL'), ('90248', 'CA'), ('02717', 'MA'),
        ('46037', 'IN'), ('85043', 'AZ'), ('06405', 'CT'),
    ])
    def test_known_zips(self, zipcode, state):
        assert addresses.zip_to_state(zipcode) == state

    def test_internally_plausible_mismatch_is_rejected(self):
        """'Atlanta, CA 30301': real city, real state, real ZIP, wrong combination.
        No single-field check catches this."""
        result = addresses.validate('100 Main St', 'Atlanta', 'CA', '30301')
        assert not result.ok
        assert any('belongs to GA' in p for p in result.problems)


class TestZipNormalisation:
    def test_leading_zero_survives_a_float(self):
        """A ZIP read from a spreadsheet arrives as 6405.0 and loses its zero."""
        assert addresses.normalize_zip('6405.0') == '06405'
        assert addresses.normalize_zip('06405') == '06405'
        assert addresses.normalize_zip(2903) == '02903'

    def test_zip_plus_four_is_trimmed(self):
        assert addresses.normalize_zip('70596-0399') == '70596'


class TestPoBox:
    def test_po_box_street_is_flagged(self):
        for text in ('PO Box 8333', 'P. O. Box 218', 'P.O. Box 60399',
                     'Post Office Box 12'):
            assert addresses.is_po_box(text), text

    def test_real_streets_are_not_flagged(self):
        for text in ('219 US Hwy. 206', '1652 North 32nd Street',
                     '13788 West Road'):
            assert not addresses.is_po_box(text), text

    def test_po_box_in_the_suite_line_is_stripped_not_fatal(self):
        """A real street plus a box number in the suite is perfectly mailable.
        Treating the suite as disqualifying dropped good companies."""
        assert addresses.strip_po_box_from_unit('P. O. Box 372') == ''
        assert 'Suite 200' in addresses.strip_po_box_from_unit('Suite 200')


class TestStreetCleaning:
    def test_page_junk_is_trimmed_to_the_real_street(self):
        raw = '7370 FAX 1-800-961-7379 Main Building 6393 Powers Avenue'
        assert addresses.clean_street(raw) == '6393 Powers Avenue'

    def test_house_number_is_preserved(self):
        """'13788 West Road' must not degrade to 'West Rd'."""
        assert addresses.clean_street('13788 West Road') == '13788 West Road'

    def test_house_number_detection(self):
        assert addresses.has_house_number('13788 West Road')
        assert addresses.has_house_number('One Southwire Drive')
        assert not addresses.has_house_number('Techmart Center')


class TestZipAnchoredFallback:
    @pytest.mark.parametrize('text,street', [
        ('11099 Broadway, Alden NY 14004', '11099 Broadway'),
        ('2900 Delk Road\nSuite 700, PMB 321\nMarietta, GA 30067',
         '2900 Delk Road'),
    ])
    def test_streets_without_a_recognised_suffix(self, text, street):
        found = addresses.parse_freeform(text)
        assert found
        assert found[0]['street'] == street

    def test_foreign_address_is_not_matched(self):
        assert not addresses.parse_freeform(
            '400 Parkhurst Square #4, Brampton, ON L6T 0C2')


class TestCountry:
    def test_blank_country_is_unknown_not_false(self):
        """A blank country field is not evidence of anything. Treating it as
        non-US would drop mailable rows."""
        assert addresses.is_us_country('') is None
        assert addresses.is_us_country('US') is True
        assert addresses.is_us_country('United States of America') is True
        assert addresses.is_us_country('GB') is False


class TestValidate:
    def test_a_good_address_passes(self):
        result = addresses.validate('1046 New Holland Avenue', 'Lancaster',
                                    'PA', '17601')
        assert result.ok
        assert result.problems == []

    def test_missing_house_number_fails(self):
        result = addresses.validate('Techmart Center', 'Santa Clara', 'CA',
                                    '95054')
        assert not result.ok
        assert any('house number' in p for p in result.problems)

    def test_county_in_the_state_field_fails(self):
        result = addresses.validate('1 Main St', 'Ithaca', 'STEUBEN COUNTY',
                                    '14850')
        assert not result.ok
        assert any('USPS code' in p for p in result.problems)
