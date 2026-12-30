"""Mount these routes under your app's authentication and approval policy."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .jobs import Conflict, Jobs, encode, owner_key

Cents = Annotated[int, Field(ge=1, le=250_000)]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Receipt(BaseModel):
    id: Key
    revision: str
    inputSha256: str


class Pending(Receipt):
    state: Literal["pending"]


class Succeeded(Receipt):
    state: Literal["succeeded"]
    result: dict


class Batch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    invoices: list[Cents] = Field(min_length=1, max_length=100)
    payment: Cents


def reports(database, current_owner, approved, *, batch_model: type[BaseModel] = Batch):
    """Bind one application-defined request schema to this calculation."""
    if (not isinstance(batch_model, type) or batch_model is BaseModel
            or not issubclass(batch_model, BaseModel)):
        raise TypeError("Supply a Pydantic request model class.")
    jobs = Jobs(database)
    router = APIRouter(responses={403: {"description": "Access or approval required"}})
    no_store = {"Cache-Control": "no-store"}
    location = {"Location": {"description": "Receipt URL", "schema": {"type": "string"}}}

    def owner(value=Depends(current_owner)):
        try:
            owner_key(value)
        except ValueError:
            raise HTTPException(403, headers=no_store) from None
        return value

    @router.get("/reports/{key}", responses={
        200: {"model": Pending | Succeeded},
        404: {"description": "No receipt for this owner and ID"},
    })
    def read(key: Key, response: Response, user=Depends(owner)):
        receipt = jobs.read(user, key)
        if receipt is None:
            raise HTTPException(404, headers=no_store)
        response.headers.update(no_store)
        return receipt

    @router.post("/reports/{key}", responses={
        200: {"model": Succeeded, "description": "Previously completed", "headers": location},
        202: {"model": Pending, "description": "Waiting for the worker", "headers": location},
        409: {"description": "ID used for different work"},
    })
    def submit(key: Key, batch: batch_model, response: Response, user=Depends(owner)):
        # Serialize once. The approval callback cannot mutate the saved input.
        try:
            snapshot = encode(batch.model_dump())
        except (TypeError, ValueError, OverflowError, RecursionError):
            raise HTTPException(
                422, "Expected a nonempty JSON object up to 64 KiB.", headers=no_store,
            ) from None
        if approved(user, key, jobs.revision, json.loads(snapshot)) is not True:
            raise HTTPException(403, headers=no_store)
        try:
            receipt = jobs.submit(user, key, json.loads(snapshot))
        except Conflict:
            raise HTTPException(
                409, "Request ID already used for different work.", headers=no_store,
            )
        response.headers.update(no_store)
        response.headers["Location"] = f"./{key}"
        response.status_code = 202 if receipt["state"] == "pending" else 200
        return receipt

    return router
