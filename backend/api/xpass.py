"""FastAPI router exposing live xPass pass-completion predictions."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from backend.api.schemas import XPassPredictRequest, XPassPredictResponse
from backend.services.xpass_gateway import XPassUnavailable, get_xpass_gateway

router = APIRouter(prefix="/api/v1/xpass", tags=["xpass"])


@router.post("/predict", response_model=XPassPredictResponse)
def predict_xpass(body: XPassPredictRequest) -> XPassPredictResponse:
    gateway = get_xpass_gateway()
    try:
        payload = gateway.predict(body.model_dump())
        return XPassPredictResponse.model_validate(payload)
    except (XPassUnavailable, ValidationError) as exc:
        raise HTTPException(status_code=503, detail="xPass scorer unavailable.") from exc
