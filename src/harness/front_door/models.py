"""Pydantic models for Factory contract v1 Front Door tools."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

OrderState = Literal[
    "queued",
    "discovering",
    "building",
    "testing",
    "deploying",
    "live",
    "failed",
]

DeliveryStatus = Literal["handled", "deferred", "rejected"]


class DescribeOutput(BaseModel):
    contract_version: Literal["1"] = "1"
    name: str
    version: str
    repo_url: str
    harnesses: list[str]
    models: list[str]


class WorldTarget(BaseModel):
    mcp_url: str
    factory_token: str
    app_token: str
    webhook_secret: str | None = None
    inbound_url: str | None = None
    inbound_secret: str | None = None
    expires_at: str | None = None


class SubmitOrderInput(BaseModel):
    order_id: str
    run_id: str
    kind: Literal["new_product", "change"]
    product_id: str | None = None
    client_name: str = ""
    request_text: str
    world: WorldTarget
    virtual_now: str
    model_gateway: dict[str, Any] | None = None


class SubmitOrderOutput(BaseModel):
    accepted: bool
    product_id: str
    message: str


class OrderStatusInput(BaseModel):
    order_id: str


class OrderStatusOutput(BaseModel):
    state: OrderState
    stage: str = ""
    note: str = ""
    release: str | None = None


class DeliverInput(BaseModel):
    product_id: str
    request_id: str
    kind: str
    virtual_now: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DeliverOutput(BaseModel):
    request_id: str
    status: DeliveryStatus
    served_by_version: str
    summary: str
