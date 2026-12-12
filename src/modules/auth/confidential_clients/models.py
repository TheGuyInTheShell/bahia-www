from sqlalchemy import Index, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync


class ConfidentialOAuthClient(BasicBaseAsync):
    __tablename__ = "auth_confidential_oauth_clients"

    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    encrypted_secret: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uris: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    token_endpoint_auth_method: Mapped[str] = mapped_column(
        String(32), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "client_id", name="uq_auth_confidential_oauth_clients_client_id"
        ),
        Index("ix_auth_confidential_oauth_clients_provider", "provider"),
    )
