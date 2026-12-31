"""Types for offline validation, registry results and the HTTP API."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

BULK_LIMIT = 100
MAX_BODY_BYTES = 512 * 1024

CAVEAT = (
    "A correctly formed CIN does not prove that a company is genuine. A CIN "
    "missing from the registry snapshot does not mean that the company does not "
    "exist or is fraudulent, because the snapshot can be out of date."
)


class FieldName(StrEnum):
    LISTING_STATUS = "listing_status"
    NIC_CODE = "nic_code"
    STATE_CODE = "state_code"
    YEAR = "year"
    COMPANY_CLASS = "company_class"
    SERIAL = "serial"


class FieldStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


class InputErrorCode(StrEnum):
    EMPTY = "EMPTY"
    LOOKS_LIKE_LLPIN = "LOOKS_LIKE_LLPIN"
    WRONG_LENGTH = "WRONG_LENGTH"


class InputError(BaseModel):
    """A problem with the whole string, found before it can be split."""

    code: InputErrorCode
    message: str


class FieldDiagnostic(BaseModel):
    """The check result for one slice, `canonical[start:end]`."""

    field: FieldName
    start: int
    end: int
    value: str
    status: FieldStatus
    message: str | None = None


class DecodedCin(BaseModel):
    """Decoded parts. A part that failed its check is None."""

    listing_status: str | None = None
    nic_code: str | None = None
    state_code: str | None = None
    state_name: str | None = None
    year: int | None = None
    company_class: str | None = None
    company_class_name: str | None = None
    serial: str | None = None


class ValidationResult(BaseModel):
    canonical: str
    valid: bool
    input_error: InputError | None = None
    fields: list[FieldDiagnostic] = []
    decoded: DecodedCin | None = None
    warnings: list[str] = []


class Verdict(StrEnum):
    INVALID_FORMAT = "INVALID_FORMAT"
    FOUND = "FOUND"
    NOT_FOUND = "NOT_FOUND"
    LOOKUP_UNAVAILABLE = "LOOKUP_UNAVAILABLE"


class CompanyRecord(BaseModel):
    """Our own field names, not data.gov.in's. The registry adapter maps to them.

    Everything is nullable until the source fields are confirmed.
    """

    name: str | None = None
    status: str | None = None
    registration_date: date | None = None
    registered_address: str | None = None
    authorized_capital: Decimal | None = None
    paid_up_capital: Decimal | None = None


class SourceFreshness(BaseModel):
    snapshot_date: date | None = Field(
        default=None, description="Date of the source data, if the source states it."
    )
    fetched_at: datetime = Field(description="When we read it from the source.")
    stale: bool = Field(description="True if this is older than our cache allows.")


class RegistryResult(BaseModel):
    """A completed lookup. `company` is None when the CIN has no record."""

    company: CompanyRecord | None
    freshness: SourceFreshness


class CinCheckResponse(BaseModel):
    cin: str = Field(description="The input after trimming and uppercasing.")
    verdict: Verdict
    input_error: InputError | None = None
    fields: list[FieldDiagnostic] = []
    decoded: DecodedCin | None = None
    warnings: list[str] = []
    company: CompanyRecord | None = None
    source_freshness: SourceFreshness | None = Field(
        default=None, description="Null when no lookup was completed."
    )
    caveat: str = CAVEAT


def _encodable(text: str) -> str:
    """JSON can hold half of a surrogate pair, which could not be sent back."""
    try:
        text.encode()
    except UnicodeEncodeError:
        raise ValueError("must be valid Unicode text") from None
    return text


class BulkCheckRequest(BaseModel):
    cins: list[Annotated[str, AfterValidator(_encodable)]] = Field(
        min_length=1,
        max_length=BULK_LIMIT,
        examples=[["U72200DL2019PTC123456", "L72200MH1995PLC123456"]],
    )


class BulkSummary(BaseModel):
    total: int
    found: int
    not_found: int
    invalid_format: int
    lookup_unavailable: int


class BulkCheckResponse(BaseModel):
    summary: BulkSummary
    results: list[CinCheckResponse] = Field(
        description="One result per input, in the same order, duplicates included."
    )


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    # Not "NOT_FOUND", which is a verdict about a CIN.
    ROUTE_NOT_FOUND = "ROUTE_NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    HTTP_ERROR = "HTTP_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ErrorDetail(BaseModel):
    location: str
    message: str


class ApiError(BaseModel):
    code: ErrorCode
    message: str
    request_id: str
    details: list[ErrorDetail] = []


class ErrorEnvelope(BaseModel):
    error: ApiError
