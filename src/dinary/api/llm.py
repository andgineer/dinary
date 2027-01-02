"""LLM provider API: /api/llm/* — status, user disable/enable and provider keys."""

import llmbroker
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from dinary.api.controllers.llm import llm_status, set_provider_disabled, set_provider_key

router = APIRouter()


class ProviderKey(BaseModel):
    key: str


def _get_llms(request: Request) -> llmbroker.AsyncBroker:
    return request.app.state.llms


def _get_optimizer(request: Request) -> llmbroker.Optimizer:
    return request.app.state.llm_optimizer


@router.get("/api/llm/status")
async def get_llm_status(request: Request) -> dict:
    return await llm_status(_get_llms(request), _get_optimizer(request))


@router.post("/api/llm/providers/{provider_name}/disable", status_code=204)
async def disable_provider(provider_name: str, request: Request) -> Response:
    await set_provider_disabled(provider_name, disabled=True, llms=_get_llms(request))
    return Response(status_code=204)


@router.post("/api/llm/providers/{provider_name}/enable", status_code=204)
async def enable_provider(provider_name: str, request: Request) -> Response:
    await set_provider_disabled(provider_name, disabled=False, llms=_get_llms(request))
    return Response(status_code=204)


@router.put("/api/llm/providers/{provider_name}/key", status_code=204)
async def set_key(provider_name: str, body: ProviderKey, request: Request) -> Response:
    await set_provider_key(provider_name, body.key, _get_llms(request))
    return Response(status_code=204)
