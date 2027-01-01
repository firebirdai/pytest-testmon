from http import HTTPStatus
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.collaboration_problem import CollaborationProblem
from ...models.exchange_receipt import ExchangeReceipt
from ...models.exchange_request import ExchangeRequest
from ...types import Response


def _get_kwargs(
    run: UUID,
    *,
    body: ExchangeRequest,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v2/runs/{run}/exchanges".format(
            run=quote(str(run), safe=""),
        ),
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> CollaborationProblem | ExchangeReceipt | None:
    if response.status_code == 200:
        response_200 = ExchangeReceipt.from_dict(response.json())

        return response_200

    if response.status_code == 400:
        response_400 = CollaborationProblem.from_dict(response.json())

        return response_400

    if response.status_code == 401:
        response_401 = CollaborationProblem.from_dict(response.json())

        return response_401

    if response.status_code == 403:
        response_403 = CollaborationProblem.from_dict(response.json())

        return response_403

    if response.status_code == 404:
        response_404 = CollaborationProblem.from_dict(response.json())

        return response_404

    if response.status_code == 409:
        response_409 = CollaborationProblem.from_dict(response.json())

        return response_409

    if response.status_code == 410:
        response_410 = CollaborationProblem.from_dict(response.json())

        return response_410

    if response.status_code == 413:
        response_413 = CollaborationProblem.from_dict(response.json())

        return response_413

    if response.status_code == 422:
        response_422 = CollaborationProblem.from_dict(response.json())

        return response_422

    if response.status_code == 429:
        response_429 = CollaborationProblem.from_dict(response.json())

        return response_429

    if response.status_code == 503:
        response_503 = CollaborationProblem.from_dict(response.json())

        return response_503

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[CollaborationProblem | ExchangeReceipt]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: ExchangeRequest,
) -> Response[CollaborationProblem | ExchangeReceipt]:
    """Exchange missing graph objects

     Check ids and add objects. An object is accepted when every child it names is held or accepted
    before it; any other id asked about or refused comes back in need. Walk down by id: a held node
    means a held subtree.

    Args:
        run (UUID):
        body (ExchangeRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | ExchangeReceipt]
    """

    kwargs = _get_kwargs(
        run=run,
        body=body,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: ExchangeRequest,
) -> CollaborationProblem | ExchangeReceipt | None:
    """Exchange missing graph objects

     Check ids and add objects. An object is accepted when every child it names is held or accepted
    before it; any other id asked about or refused comes back in need. Walk down by id: a held node
    means a held subtree.

    Args:
        run (UUID):
        body (ExchangeRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | ExchangeReceipt
    """

    return sync_detailed(
        run=run,
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: ExchangeRequest,
) -> Response[CollaborationProblem | ExchangeReceipt]:
    """Exchange missing graph objects

     Check ids and add objects. An object is accepted when every child it names is held or accepted
    before it; any other id asked about or refused comes back in need. Walk down by id: a held node
    means a held subtree.

    Args:
        run (UUID):
        body (ExchangeRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | ExchangeReceipt]
    """

    kwargs = _get_kwargs(
        run=run,
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: ExchangeRequest,
) -> CollaborationProblem | ExchangeReceipt | None:
    """Exchange missing graph objects

     Check ids and add objects. An object is accepted when every child it names is held or accepted
    before it; any other id asked about or refused comes back in need. Walk down by id: a held node
    means a held subtree.

    Args:
        run (UUID):
        body (ExchangeRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | ExchangeReceipt
    """

    return (
        await asyncio_detailed(
            run=run,
            client=client,
            body=body,
        )
    ).parsed
