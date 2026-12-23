"""Request schemas for the applications API."""

from pydantic import BaseModel

from app.applications.stages import ApplicationStage


class ApplicationStatusUpdate(BaseModel):
    """Body of PATCH /applications/{id}/status; unknown stages are rejected with 422."""

    status: ApplicationStage
