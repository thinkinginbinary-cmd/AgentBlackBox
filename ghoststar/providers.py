"""Record observable, non-streaming provider responses as portable JSON."""

from . import snapshot


def _request(request):
    if request.get("stream"):
        raise ValueError("Provider recording requires a non-streaming request")
    forbidden = {"extra_headers", "extra_query", "extra_body", "timeout", "api_key"}
    if forbidden.intersection(request):
        raise ValueError("Configure transport options on the provider client")
    return snapshot(request)


def _create(box, name, request, endpoint):
    request = _request(request)

    def execute():
        response = endpoint().create(**request)
        return response.model_dump(mode="json", by_alias=True)

    return box.call(name, request, execute if endpoint is not None else None)


async def _acreate(box, name, request, endpoint):
    request = _request(request)

    async def execute():
        response = await endpoint().create(**request)
        return response.model_dump(mode="json", by_alias=True)

    return await box.call(name, request, execute if endpoint is not None else None)


def openai_responses(box, *, client=None, **request):
    """Record or replay OpenAI Responses.create and return its JSON response."""
    return _create(box, "openai.responses.create", request,
                   None if client is None else lambda: client.responses)


async def async_openai_responses(box, *, client=None, **request):
    """Async OpenAI Responses.create adapter for AsyncGhoststar."""
    return await _acreate(box, "openai.responses.create", request,
                          None if client is None else lambda: client.responses)


def openai_chat(box, *, client=None, **request):
    """Record or replay OpenAI Chat Completions.create."""
    return _create(box, "openai.chat.completions.create", request,
                   None if client is None else lambda: client.chat.completions)


async def async_openai_chat(box, *, client=None, **request):
    """Async OpenAI Chat Completions.create adapter."""
    return await _acreate(box, "openai.chat.completions.create", request,
                          None if client is None else lambda: client.chat.completions)


def anthropic_messages(box, *, client=None, **request):
    """Record or replay Anthropic Messages.create and return its JSON response."""
    return _create(box, "anthropic.messages.create", request,
                   None if client is None else lambda: client.messages)


async def async_anthropic_messages(box, *, client=None, **request):
    """Async Anthropic Messages.create adapter for AsyncGhoststar."""
    return await _acreate(box, "anthropic.messages.create", request,
                          None if client is None else lambda: client.messages)
