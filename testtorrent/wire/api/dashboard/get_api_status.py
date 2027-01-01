from http import HTTPStatus
from typing import Any

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.get_api_status_response_200 import GetApiStatusResponse200
from ...models.get_api_status_response_401 import GetApiStatusResponse401
from ...models.get_api_status_response_429 import GetApiStatusResponse429
from ...models.get_api_status_response_503 import GetApiStatusResponse503
from ...types import Response


def _get_kwargs() -> dict[str, Any]:

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/api/status",
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> (
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
    | None
):
    if response.status_code == 200:
        response_200 = GetApiStatusResponse200.from_dict(response.json())

        return response_200

    if response.status_code == 401:
        response_401 = GetApiStatusResponse401.from_dict(response.json())

        return response_401

    if response.status_code == 429:
        response_429 = GetApiStatusResponse429.from_dict(response.json())

        return response_429

    if response.status_code == 503:
        response_503 = GetApiStatusResponse503.from_dict(response.json())

        return response_503

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
) -> Response[
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
]:
    """Read test run status

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[GetApiStatusResponse200 | GetApiStatusResponse401 | GetApiStatusResponse429 | GetApiStatusResponse503]
    """

    kwargs = _get_kwargs()

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    *,
    client: AuthenticatedClient,
) -> (
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
    | None
):
    """Read test run status

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        GetApiStatusResponse200 | GetApiStatusResponse401 | GetApiStatusResponse429 | GetApiStatusResponse503
    """

    return sync_detailed(
        client=client,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
) -> Response[
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
]:
    """Read test run status

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[GetApiStatusResponse200 | GetApiStatusResponse401 | GetApiStatusResponse429 | GetApiStatusResponse503]
    """

    kwargs = _get_kwargs()

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    *,
    client: AuthenticatedClient,
) -> (
    GetApiStatusResponse200
    | GetApiStatusResponse401
    | GetApiStatusResponse429
    | GetApiStatusResponse503
    | None
):
    """Read test run status

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        GetApiStatusResponse200 | GetApiStatusResponse401 | GetApiStatusResponse429 | GetApiStatusResponse503
    """

    return (
        await asyncio_detailed(
            client=client,
        )
    ).parsed
