import builtins
import random
import re
import socket
from datetime import date, datetime, timezone

import pytest

from backend import validator
from backend.models import FieldName, FieldStatus, InputErrorCode
from backend.validator import validate_cin

TODAY = date(2026, 12, 31)
VALID = "U72200DL2019PTC123456"  # made up
SPEC_REGEX = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$", re.ASCII)


def check(raw):
    return validate_cin(raw, today=TODAY)


def statuses(result):
    return {f.field: f.status for f in result.fields}


def test_valid_cin_is_decoded():
    result = check(VALID)
    assert result.valid
    assert result.input_error is None
    assert result.warnings == []
    assert result.decoded.model_dump() == {
        "listing_status": "Unlisted",
        "nic_code": "72200",
        "state_code": "DL",
        "state_name": "Delhi",
        "year": 2019,
        "company_class": "PTC",
        "company_class_name": "Private limited company",
        "serial": "123456",
    }


def test_listed_cin_is_valid():
    result = check("L72200MH1995PLC123456")
    assert result.valid
    assert result.warnings == []
    assert result.decoded.listing_status == "Listed"
    assert result.decoded.company_class == "PLC"


def test_input_is_trimmed_and_uppercased():
    result = check(f"  {VALID.lower()}\n")
    assert result.valid
    assert result.canonical == VALID


def test_fields_cover_the_whole_string_in_order():
    result = check(VALID)
    assert "".join(f.value for f in result.fields) == VALID
    assert [(f.start, f.end) for f in result.fields] == [
        (0, 1), (1, 6), (6, 8), (8, 12), (12, 15), (15, 21),
    ]


@pytest.mark.parametrize("raw", ["", "   ", "\n\t"])
def test_empty_input(raw):
    assert check(raw).input_error.code is InputErrorCode.EMPTY


@pytest.mark.parametrize("raw", ["AAB-1234", "aab1234", "AAB 1234", " aab-1234 "])
def test_llpin_gets_its_own_error(raw):
    result = check(raw)
    assert not result.valid
    assert result.input_error.code is InputErrorCode.LOOKS_LIKE_LLPIN
    assert "mca.gov.in" in result.input_error.message


@pytest.mark.parametrize("raw", [VALID[:-1], VALID + "7", "hello"])
def test_wrong_length(raw):
    result = check(raw)
    assert result.input_error.code is InputErrorCode.WRONG_LENGTH
    assert str(len(raw)) in result.input_error.message
    assert result.fields == []
    assert result.decoded is None


def test_inner_spaces_are_explained():
    result = check("U72200 DL 2019 PTC 123456")
    assert "spaces" in result.input_error.message


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ("X72200DL2019PTC123456", FieldName.LISTING_STATUS),
        ("U7220ADL2019PTC123456", FieldName.NIC_CODE),
        ("U72200D12019PTC123456", FieldName.STATE_CODE),
        ("U72200DL2O19PTC123456", FieldName.YEAR),
        ("U72200DL2019PT1123456", FieldName.COMPANY_CLASS),
        ("U72200DL2019PTC12345X", FieldName.SERIAL),
    ],
)
def test_only_the_broken_field_is_an_error(raw, field):
    result = check(raw)
    assert not result.valid
    assert [f for f, s in statuses(result).items() if s is FieldStatus.ERROR] == [field]
    assert getattr(result.decoded, field.value) is None
    assert sum(v is None for v in result.decoded.model_dump().values()) <= 2


def test_letter_o_in_a_digit_field_gets_a_hint():
    year = check("U72200DL2O19PTC123456").fields[3]
    assert "must be 4 digits" in year.message
    assert "letter O" in year.message


def test_every_broken_field_is_reported():
    result = check("X7220ADL2019PTC12345X")
    assert list(statuses(result).values()).count(FieldStatus.ERROR) == 3


def test_current_year_is_valid_and_next_year_is_not():
    assert check("U72200DL2026PTC123456").valid
    result = check("U72200DL2027PTC123456")
    assert not result.valid
    assert "future" in result.fields[3].message


def test_default_date_uses_indian_time(monkeypatch):
    # 20:00 UTC on 31 Dec is already 01:30 on 1 Jan in India.
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(validator, "datetime", FrozenDatetime)
    assert validate_cin("U72200DL2027PTC123456").valid


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ("U72200ZZ2019PTC123456", FieldName.STATE_CODE),
        ("U72200DL2019XYZ123456", FieldName.COMPANY_CLASS),
    ],
)
def test_unfamiliar_codes_warn_but_stay_valid(raw, field):
    result = check(raw)
    assert result.valid
    assert statuses(result)[field] is FieldStatus.WARNING
    assert len(result.warnings) == 1
    assert getattr(result.decoded, field.value) is not None


@pytest.mark.parametrize("code", ["OR", "OD", "TG", "TS", "UR", "UT"])
def test_old_and_new_state_codes_are_both_known(code):
    assert check(f"U72200{code}2019PTC123456").warnings == []


def test_digits_from_other_scripts_are_rejected():
    assert not check("U72200DL२०१९PTC123456").valid


def test_agrees_with_the_spec_regex_on_random_edits():
    rng = random.Random(0)
    seen = {True: 0, False: 0}
    for _ in range(5000):
        chars = list(VALID)
        for _ in range(rng.randint(1, 2)):
            chars[rng.randrange(21)] = rng.choice("LUAZO059-")
        cin = "".join(chars)
        expected = bool(SPEC_REGEX.match(cin)) and int(cin[8:12]) <= TODAY.year
        assert check(cin).valid is expected, cin
        seen[expected] += 1
    assert min(seen.values()) > 500


def test_validation_performs_no_io(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("validation tried to perform I/O")

    with monkeypatch.context() as m:
        m.setattr(builtins, "open", forbidden)
        m.setattr(socket, "socket", forbidden)
        for raw in (VALID, "U72200ZZ2O19XYZ123456", "AAB-1234", ""):
            validate_cin(raw)
