import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Application(Base):
    __tablename__ = "application"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("user.id"), nullable=False)
    stored_job_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("stored_job.id"), nullable=False
    )
    pipeline_run_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), ForeignKey("pipeline_run.id"), nullable=True
    )

    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    cover_letter_generated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cover_letter_text: Mapped[str | None] = mapped_column(String, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    # factors, strengths, gaps, flags and integrity findings from the match step
    match_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    follow_up_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    last_follow_up_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="applications")  # type: ignore[name-defined]  # noqa: F821
    stored_job: Mapped["StoredJob"] = relationship("StoredJob", back_populates="applications")  # type: ignore[name-defined]  # noqa: F821
    pipeline_run: Mapped["PipelineRun | None"] = relationship(  # noqa: F821
        "PipelineRun", back_populates="applications"
    )  # type: ignore[name-defined]
    notifications: Mapped[list["Notification"]] = relationship(  # noqa: F821
        "Notification", back_populates="application"
    )  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<Application {self.id} status={self.status}>"
