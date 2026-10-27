from datetime import datetime
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtensionCompatibility(StrictSchema):
    min: str
    max_exclusive: str


class Selectors(StrictSchema):
    message_container: str = Field(min_length=1, max_length=512)
    message_body: str = Field(min_length=1, max_length=512)
    message_role: str = Field(min_length=1, max_length=512)
    composer: str = Field(min_length=1, max_length=512)
    send_control: str | None = Field(default=None, min_length=1, max_length=512)


class RoleValues(StrictSchema):
    user: set[str] = Field(min_length=1)
    assistant: set[str] = Field(min_length=1)


class PlatformManifestDraft(StrictSchema):
    manifest_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=64)
    schema_version: int = 1
    version: str
    client: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=64)
    domains: list[str] = Field(min_length=1, max_length=10)
    extension_compatibility: ExtensionCompatibility
    selectors: Selectors
    role_values: RoleValues
    composer_kind: str = Field(pattern=r"^(textarea|contenteditable)$")
    submit_mode: str = Field(pattern=r"^(disabled|click_control|keyboard_enter)$")
    issued_at: datetime

    @field_validator("version")
    @classmethod
    def semver(cls, value: str) -> str:
        if not re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", value):
            raise ValueError("version must be SemVer")
        return value

    @field_validator("domains")
    @classmethod
    def valid_domains(cls, values: list[str]) -> list[str]:
        pattern = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.I)
        if len(set(values)) != len(values) or any(not pattern.fullmatch(host) for host in values):
            raise ValueError("domains must be unique HTTPS hostnames")
        return values

    @model_validator(mode="after")
    def check_submission(self):
        if (self.submit_mode == "click_control") != (self.selectors.send_control is not None):
            raise ValueError("send_control is required only for click_control")
        if self.client != self.manifest_id:
            raise ValueError("client must equal manifest_id")
        return self


class PlatformManifestRead(StrictSchema):
    id: int
    manifest_id: str
    version: str
    manifest: dict
    status: str
    enabled: bool
    created_by: int

    @classmethod
    def from_model(cls, row):
        return cls(id=row.id, manifest_id=row.manifest_id, version=row.version,
                   manifest=row.manifest, status=row.status, enabled=row.enabled,
                   created_by=row.created_by)
