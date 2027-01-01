from http import HTTPStatus
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.collaboration_problem import CollaborationProblem
from ...models.completion_receipt import CompletionReceipt
from ...models.completion_request import CompletionRequest
from ...types import Response


def _get_kwargs(
    run: UUID,
    *,
    body: CompletionRequest,
    if_match: str,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}
    headers["If-Match"] = if_match

    _kwargs: dict[str, Any] = {
        "method": "put",
        "url": "/v2/runs/{run}/completion".format(
            run=quote(str(run), safe=""),
        ),
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> CollaborationProblem | CompletionReceipt | None:
    if response.status_code == 200:
        response_200 = CompletionReceipt.from_dict(response.json())

        return response_200

    if response.status_code == 201:
        response_201 = CompletionReceipt.from_dict(response.json())

        return response_201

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

    if response.status_code == 412:
        response_412 = CollaborationProblem.from_dict(response.json())

        return response_412

    if response.status_code == 413:
        response_413 = CollaborationProblem.from_dict(response.json())

        return response_413

    if response.status_code == 422:
        response_422 = CollaborationProblem.from_dict(response.json())

        return response_422

    if response.status_code == 428:
        response_428 = CollaborationProblem.from_dict(response.json())

        return response_428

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
) -> Response[CollaborationProblem | CompletionReceipt]:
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
    body: CompletionRequest,
    if_match: str,
) -> Response[CollaborationProblem | CompletionReceipt]:
    """Complete a run

     Reconcile the last observation batch and current required obligations atomically. A failed required
    cleanup fails the aggregate. Failure is a domain outcome.

    Args:
        run (UUID):
        if_match (str):
        body (CompletionRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | CompletionReceipt]
    """

    kwargs = _get_kwargs(
        run=run,
        body=body,
        if_match=if_match,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: CompletionRequest,
    if_match: str,
) -> CollaborationProblem | CompletionReceipt | None:
    """Complete a run

     Reconcile the last observation batch and current required obligations atomically. A failed required
    cleanup fails the aggregate. Failure is a domain outcome.

    Args:
        run (UUID):
        if_match (str):
        body (CompletionRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | CompletionReceipt
    """

    return sync_detailed(
        run=run,
        client=client,
        body=body,
        if_match=if_match,
    ).parsed


async def asyncio_detailed(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: CompletionRequest,
    if_match: str,
) -> Response[CollaborationProblem | CompletionReceipt]:
    """Complete a run

     Reconcile the last observation batch and current required obligations atomically. A failed required
    cleanup fails the aggregate. Failure is a domain outcome.

    Args:
        run (UUID):
        if_match (str):
        body (CompletionRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | CompletionReceipt]
    """

    kwargs = _get_kwargs(
        run=run,
        body=body,
        if_match=if_match,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    run: UUID,
    *,
    client: AuthenticatedClient,
    body: CompletionRequest,
    if_match: str,
) -> CollaborationProblem | CompletionReceipt | None:
    """Complete a run

     Reconcile the last observation batch and current required obligations atomically. A failed required
    cleanup fails the aggregate. Failure is a domain outcome.

    Args:
        run (UUID):
        if_match (str):
        body (CompletionRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | CompletionReceipt
    """

    return (
        await asyncio_detailed(
            run=run,
            client=client,
            body=body,
            if_match=if_match,
        )
    ).parsed
