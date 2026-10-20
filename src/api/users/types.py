"""Pydantic contracts for user API request and response payloads."""

from pydantic import BaseModel, Field


class LocalePreferenceRequest(BaseModel):
    value: str = Field(min_length=2, max_length=35)


class LocalePreferenceResponse(BaseModel):
    value: str
