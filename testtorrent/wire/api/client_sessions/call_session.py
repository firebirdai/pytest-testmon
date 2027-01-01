from http import HTTPStatus
from typing import Any

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.call_session_body import CallSessionBody
from ...types import Response


def _get_kwargs(
    *,
    body: CallSessionBody,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v2/session",
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | None:
    if response.status_code == 200:
        return None

    if response.status_code == 400:
        return None

    if response.status_code == 401:
        return None

    if response.status_code == 429:
        return None

    if response.status_code == 503:
        return None

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Any]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
    body: CallSessionBody,
) -> Response[Any]:
    """Call a test session method

     Send JSON-RPC 2.0 requests for registration, selection, scheduling and observations. live_work takes
    [execution_id, active_nodeids, candidate_nodeids] and returns candidate IDs active in another
    execution of this project and environment. Each list holds up to 128 strings. Each call replaces the
    previous announcement for five seconds. Busy IDs only influence scheduling. Use live_test_inputs
    with [execution_id, candidate_nodeids] to check completed observations against local inputs. A valid
    call can return a JSON-RPC error in the body.

    Args:
        body (CallSessionBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
    body: CallSessionBody,
) -> Response[Any]:
    """Call a test session method

     Send JSON-RPC 2.0 requests for registration, selection, scheduling and observations. live_work takes
    [execution_id, active_nodeids, candidate_nodeids] and returns candidate IDs active in another
    execution of this project and environment. Each list holds up to 128 strings. Each call replaces the
    previous announcement for five seconds. Busy IDs only influence scheduling. Use live_test_inputs
    with [execution_id, candidate_nodeids] to check completed observations against local inputs. A valid
    call can return a JSON-RPC error in the body.

    Args:
        body (CallSessionBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)
