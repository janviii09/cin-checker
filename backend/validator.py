"""Offline CIN syntax validation. Nothing in this module may perform I/O."""

import re
from datetime import date, datetime, timedelta, timezone

from .codes import COMPANY_CLASSES, STATE_CODES
from .models import (
    DecodedCin,
    FieldDiagnostic,
    FieldName,
    FieldStatus,
    InputError,
    InputErrorCode,
    ValidationResult,
)

CIN_LENGTH = 21

# [0-9] rather than \d: in Python, \d also matches digits from other scripts.
_LLPIN = re.compile(r"[A-Z]{3}[ -]?[0-9]{4}")

# (field, start, end, allowed characters, what the message says it must be)
_LAYOUT = (
    (FieldName.LISTING_STATUS, 0, 1, re.compile(r"[LU]"), "L (listed) or U (unlisted)"),
    (FieldName.NIC_CODE, 1, 6, re.compile(r"[0-9]{5}"), "5 digits"),
    (FieldName.STATE_CODE, 6, 8, re.compile(r"[A-Z]{2}"), "2 letters"),
    (FieldName.YEAR, 8, 12, re.compile(r"[0-9]{4}"), "4 digits"),
    (FieldName.COMPANY_CLASS, 12, 15, re.compile(r"[A-Z]{3}"), "3 letters"),
    (FieldName.SERIAL, 15, 21, re.compile(r"[0-9]{6}"), "6 digits"),
)

_LABELS = {
    FieldName.LISTING_STATUS: "Listing status",
    FieldName.NIC_CODE: "NIC code",
    FieldName.STATE_CODE: "State code",
    FieldName.YEAR: "Year",
    FieldName.COMPANY_CLASS: "Company class",
    FieldName.SERIAL: "Serial number",
}

_DIGIT_FIELDS = {FieldName.NIC_CODE, FieldName.YEAR, FieldName.SERIAL}

# A fixed offset, because zoneinfo may read timezone files. India has no DST.
_IST = timezone(timedelta(hours=5, minutes=30))


def canonicalize(raw: str) -> str:
    return raw.strip().upper()


def validate_cin(raw: str, today: date | None = None) -> ValidationResult:
    """Check and decode a CIN. `today` defaults to the current date in India."""
    cin = canonicalize(raw)

    input_error = _check_input(cin)
    if input_error:
        return ValidationResult(canonical=cin, valid=False, input_error=input_error)

    current_year = (today or datetime.now(_IST).date()).year
    fields = [
        _check_field(field, start, end, cin[start:end], pattern, expected, current_year)
        for field, start, end, pattern, expected in _LAYOUT
    ]
    return ValidationResult(
        canonical=cin,
        valid=all(f.status is not FieldStatus.ERROR for f in fields),
        fields=fields,
        decoded=_decode(fields),
        warnings=[f.message for f in fields if f.status is FieldStatus.WARNING],
    )


def _check_input(cin: str) -> InputError | None:
    if not cin:
        return InputError(code=InputErrorCode.EMPTY, message="Enter a CIN.")
    if _LLPIN.fullmatch(cin):
        return InputError(
            code=InputErrorCode.LOOKS_LIKE_LLPIN,
            message=(
                "This looks like an LLPIN. Limited Liability Partnerships have "
                "an LLPIN instead of a CIN, and this tool checks only CINs. Look it "
                "up under View Company/LLP Master Data on mca.gov.in."
            ),
        )
    if len(cin) != CIN_LENGTH:
        message = f"A CIN has {CIN_LENGTH} characters; this has {len(cin)}."
        if re.search(r"[\s-]", cin):
            message += " Remove the spaces or hyphens inside it."
        return InputError(code=InputErrorCode.WRONG_LENGTH, message=message)
    return None


def _check_field(
    field: FieldName,
    start: int,
    end: int,
    value: str,
    pattern: re.Pattern[str],
    expected: str,
    current_year: int,
) -> FieldDiagnostic:
    label = _LABELS[field]
    status, message = FieldStatus.OK, None

    if not pattern.fullmatch(value):
        status = FieldStatus.ERROR
        message = f"{label} must be {expected}, but got '{value}'."
        if field in _DIGIT_FIELDS and "O" in value:
            message += " It contains the letter O; check whether it should be zero."
    elif field is FieldName.YEAR and int(value) > current_year:
        status = FieldStatus.ERROR
        message = f"{label} {value} is in the future."
    elif field is FieldName.STATE_CODE and value not in STATE_CODES:
        status = FieldStatus.WARNING
        message = f"{label} '{value}' is not in our list, which may be incomplete."
    elif field is FieldName.COMPANY_CLASS and value not in COMPANY_CLASSES:
        status = FieldStatus.WARNING
        message = f"{label} '{value}' is not in our list, which may be incomplete."

    return FieldDiagnostic(
        field=field, start=start, end=end, value=value, status=status, message=message
    )


def _decode(fields: list[FieldDiagnostic]) -> DecodedCin:
    usable = {f.field: f.value for f in fields if f.status is not FieldStatus.ERROR}
    listing = usable.get(FieldName.LISTING_STATUS)
    year = usable.get(FieldName.YEAR)
    state = usable.get(FieldName.STATE_CODE)
    company_class = usable.get(FieldName.COMPANY_CLASS)
    return DecodedCin(
        listing_status={"L": "Listed", "U": "Unlisted"}.get(listing),
        nic_code=usable.get(FieldName.NIC_CODE),
        state_code=state,
        state_name=STATE_CODES.get(state),
        year=int(year) if year else None,
        company_class=company_class,
        company_class_name=COMPANY_CLASSES.get(company_class),
        serial=usable.get(FieldName.SERIAL),
    )
