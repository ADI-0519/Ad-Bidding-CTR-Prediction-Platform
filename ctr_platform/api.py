"""Bounded prediction serving; local service time is not a client-side SLO."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from math import isfinite
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from ctr_platform.bidding import MAX_MONEY_MICROS, bid_from_ctr
from ctr_platform.model import ModelBundle, load_bundle

FeatureValue = Annotated[StrictStr, Field(max_length=4096)] | StrictInt | StrictFloat | None
FeatureName = Annotated[StrictStr, Field(min_length=1, max_length=128)]
ApiFeatureRow = Annotated[dict[FeatureName, FeatureValue], Field(max_length=128)]
MoneyMicros = Annotated[StrictInt, Field(ge=0, le=MAX_MONEY_MICROS)]


class RequestMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    request_id: Annotated[StrictStr, Field(min_length=1, max_length=256)]

    @field_validator("request_id")
    @classmethod
    def nonblank_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("request_id must not be blank")
        return value


class PredictionRequest(RequestMetadata):
    """A bounded batch of one-candidate feature rows, not a batch of auctions."""

    features: Annotated[list[ApiFeatureRow], Field(min_length=1, max_length=256)]


class BidRequest(RequestMetadata):
    features: ApiFeatureRow
    value_per_click_micros: MoneyMicros
    max_bid_cpm_micros: MoneyMicros
    floor_cpm_micros: MoneyMicros = 0
    currency: Literal["USD"] = "USD"


def _predict_checked(bundle: ModelBundle, rows: list[dict[str, FeatureValue]]) -> list[float]:
    result = bundle.predict(rows)
    try:
        values = np.asarray(result, dtype=float)
        valid = (
            values.shape == (len(rows),)
            and np.isfinite(values).all()
            and ((values >= 0) & (values <= 1)).all()
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("invalid prediction output") from exc
    if not valid:
        raise RuntimeError("invalid prediction output")
    return values.tolist()


def _observe_exception(future: asyncio.Future[list[float]]) -> None:
    # Timed-out callers no longer await this future, but a late failure is observed.
    if not future.cancelled():
        future.exception()


def create_app(
    bundle_path: Path | str,
    *,
    max_in_flight: int = 2,
    timeout_ms: float = 100,
) -> FastAPI:
    """Create one process-local bounded service; each lifespan loads once.

    Native inference cannot be cancelled. Timed-out work retains its admission
    slot until its executor future finishes, preventing abandoned-work growth.
    """
    if isinstance(max_in_flight, bool) or not isinstance(max_in_flight, int):
        raise TypeError("max_in_flight must be a positive integer")
    if max_in_flight <= 0:
        raise ValueError("max_in_flight must be positive")
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, (int, float)):
        raise TypeError("timeout_ms must be a positive finite number")
    if timeout_ms <= 0 or not isfinite(timeout_ms):
        raise ValueError("timeout_ms must be positive and finite")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        bundle = load_bundle(bundle_path)
        _predict_checked(bundle, [{name: None for name in bundle.feature_schema}])
        executor = ThreadPoolExecutor(max_workers=max_in_flight, thread_name_prefix="ctr-score")
        app.state.bundle = bundle
        app.state.executor = executor
        app.state.admission = BoundedSemaphore(max_in_flight)
        try:
            yield
        finally:
            executor.shutdown(wait=True, cancel_futures=False)

    app = FastAPI(title="CTR prediction service", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Echoing input is unnecessary and can make a NaN validation error itself
        # fail JSON serialization. Keep only safe schema diagnostics.
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
                    for error in exc.errors()
                ]
            },
        )

    @app.get("/health")
    async def health() -> dict[str, str | int]:
        return {
            "status": "ready",
            "bundle_id": app.state.bundle.bundle_id,
            "max_in_flight": max_in_flight,
        }

    async def score_rows(rows: list[dict[str, FeatureValue]], *, deadline: float) -> list[float]:
        loop = asyncio.get_running_loop()
        admission: BoundedSemaphore = app.state.admission
        if not admission.acquire(blocking=False):
            raise HTTPException(503, "Inference capacity is busy", headers={"Retry-After": "1"})

        try:
            job = app.state.executor.submit(_predict_checked, app.state.bundle, rows)
        except Exception as exc:
            admission.release()
            raise HTTPException(500, "Prediction failed") from exc

        # Release belongs to actual job completion, never HTTP task cancellation.
        job.add_done_callback(lambda _job: admission.release())
        wrapped = asyncio.wrap_future(job)
        wrapped.add_done_callback(_observe_exception)
        try:
            probabilities = await asyncio.wait_for(
                asyncio.shield(wrapped), timeout=max(0, deadline - loop.time())
            )
        except TimeoutError as exc:
            raise HTTPException(504, "Prediction exceeded the local service budget") from exc
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(422, "Features do not match the model contract") from exc
        except Exception as exc:
            raise HTTPException(500, "Prediction failed") from exc

        if loop.time() > deadline:
            raise HTTPException(504, "Prediction exceeded the local service budget")
        return probabilities

    @app.post("/predict")
    async def predict(payload: PredictionRequest) -> dict[str, str | int | list[float]]:
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1_000
        probabilities = await score_rows(payload.features, deadline=deadline)
        return {
            "request_id": payload.request_id,
            "bundle_id": app.state.bundle.bundle_id,
            "probabilities": probabilities,
            "prediction_count": len(probabilities),
        }

    @app.post("/bid")
    async def bid(payload: BidRequest) -> dict[str, str | int | float]:
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1_000
        probability = (await score_rows([payload.features], deadline=deadline))[0]
        decision = bid_from_ctr(
            probability,
            value_per_click_micros=payload.value_per_click_micros,
            max_bid_cpm_micros=payload.max_bid_cpm_micros,
            floor_cpm_micros=payload.floor_cpm_micros,
        )
        if asyncio.get_running_loop().time() > deadline:
            raise HTTPException(504, "Prediction exceeded the local service budget")
        return {
            "request_id": payload.request_id,
            "bundle_id": app.state.bundle.bundle_id,
            "ctr": probability,
            "bid_cpm_micros": decision.bid_cpm_micros,
            "reason": decision.reason,
            "currency": "USD",
            "prediction_count": 1,
        }

    return app
