"""Offline replay of MCP tools/call using an initialized client in record mode."""
from . import snapshot


async def call_tool(box, server, name, arguments, *, session=None):
    """Return the JSON representation of an MCP CallToolResult, including isError.

    server is a stable identifier chosen by the caller. Transport setup and
    teardown belong to the caller. No SDK import or connection is needed to replay.
    """
    if type(server) is not str or not server or type(name) is not str or not name:
        raise ValueError("Expected nonempty server and tool names")
    if type(arguments) is not dict:
        raise TypeError("Expected a JSON object for MCP arguments")
    request = {"server": server, "name": name, "arguments": snapshot(arguments)}

    async def execute():
        result = await session.call_tool(name, arguments=request["arguments"])
        return result.model_dump(mode="json", by_alias=True, exclude_none=True)

    return await box.call("mcp.tools/call", request, execute if session is not None else None)
