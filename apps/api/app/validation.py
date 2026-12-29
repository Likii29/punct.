from typing import Annotated
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

_ZONES = available_timezones() | {"UTC", "Asia/Calcutta"}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _timezone(v: str) -> str:
    if v not in _ZONES:
        raise ValueError("Choose a valid time zone.")
    return v


def _website(v: str | None) -> str | None:
    if not v:
        return None
    url = v if "://" in v else f"https://{v}"
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or "." not in parts.netloc or len(url) > 200:
        raise ValueError("Enter a web address like example.com.")
    return url


def _blank_to_none(v: str | None) -> str | None:
    return v or None


Timezone = Annotated[str, AfterValidator(_timezone)]
Website = Annotated[str | None, AfterValidator(_website)]
PersonName = Annotated[str, StringConstraints(min_length=1, max_length=120)]
JobTitle = Annotated[Annotated[str, StringConstraints(max_length=80)] | None, AfterValidator(_blank_to_none)]
