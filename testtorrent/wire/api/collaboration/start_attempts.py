from http import HTTPStatus
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.attempt_batch import AttemptBatch
from ...models.attempt_receipt_page import AttemptReceiptPage
from ...models.collaboration_problem import CollaborationProblem
from ...types import Response


def _get_kwargs(
    run: UUID,
    batch: int,
    *,
    body: AttemptBatch,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "put",
        "url": "/v2/runs/{run}/attempts/{batch}".format(
            run=quote(str(run), safe=""),
            batch=quote(str(batch), safe=""),
        ),
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> AttemptReceiptPage | CollaborationProblem | None:
    if response.status_code == 200:
        response_200 = AttemptReceiptPage.from_dict(response.json())

        return response_200

    if response.status_code == 201:
        response_201 = AttemptReceiptPage.from_dict(response.json())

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
) -> Response[AttemptReceiptPage | CollaborationProblem]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    run: UUID,
    batch: int,
    *,
    client: AuthenticatedClient,
    body: AttemptBatch,
) -> Response[AttemptReceiptPage | CollaborationProblem]:
    """Start a batch of questions

     Record issued order without claiming exclusive execution. A live run may name a question its plan
    does not list, after sending the question's nodes by exchange; the question joins its plan, and its
    state and answer arrive in the plan like any other. A new collection starts at batch 1. Identical
    retries return the original complete receipt page.

    Args:
        run (UUID):
        batch (int):
        body (AttemptBatch):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[AttemptReceiptPage | CollaborationProblem]
    """

    kwargs = _get_kwargs(
        run=run,
        batch=batch,
        body=body,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    run: UUID,
    batch: int,
    *,
    client: AuthenticatedClient,
    body: AttemptBatch,
) -> AttemptReceiptPage | CollaborationProblem | None:
    """Start a batch of questions

     Record issued order without claiming exclusive execution. A live run may name a question its plan
    does not list, after sending the question's nodes by exchange; the question joins its plan, and its
    state and answer arrive in the plan like any other. A new collection starts at batch 1. Identical
    retries return the original complete receipt page.

    Args:
        run (UUID):
        batch (int):
        body (AttemptBatch):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        AttemptReceiptPage | CollaborationProblem
    """

    return sync_detailed(
        run=run,
        batch=batch,
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    run: UUID,
    batch: int,
    *,
    client: AuthenticatedClient,
    body: AttemptBatch,
) -> Response[AttemptReceiptPage | CollaborationProblem]:
    """Start a batch of questions

     Record issued order without claiming exclusive execution. A live run may name a question its plan
    does not list, after sending the question's nodes by exchange; the question joins its plan, and its
    state and answer arrive in the plan like any other. A new collection starts at batch 1. Identical
    retries return the original complete receipt page.

    Args:
        run (UUID):
        batch (int):
        body (AttemptBatch):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[AttemptReceiptPage | CollaborationProblem]
    """

    kwargs = _get_kwargs(
        run=run,
        batch=batch,
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    run: UUID,
    batch: int,
    *,
    client: AuthenticatedClient,
    body: AttemptBatch,
) -> AttemptReceiptPage | CollaborationProblem | None:
    """Start a batch of questions

     Record issued order without claiming exclusive execution. A live run may name a question its plan
    does not list, after sending the question's nodes by exchange; the question joins its plan, and its
    state and answer arrive in the plan like any other. A new collection starts at batch 1. Identical
    retries return the original complete receipt page.

    Args:
        run (UUID):
        batch (int):
        body (AttemptBatch):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        AttemptReceiptPage | CollaborationProblem
    """

    return (
        await asyncio_detailed(
            run=run,
            batch=batch,
            client=client,
            body=body,
        )
    ).parsed
