from http import HTTPStatus
from typing import Any, cast

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.post_v2_proofs_certify_batch_body import PostV2ProofsCertifyBatchBody
from ...models.post_v2_proofs_certify_batch_response_200_item import (
    PostV2ProofsCertifyBatchResponse200Item,
)
from ...models.proof_error import ProofError
from ...types import Response


def _get_kwargs(
    *,
    body: PostV2ProofsCertifyBatchBody,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v2/proofs/certify-batch",
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item] | None:
    if response.status_code == 200:
        response_200 = []
        _response_200 = response.json()
        for response_200_item_data in _response_200:
            response_200_item = PostV2ProofsCertifyBatchResponse200Item.from_dict(
                response_200_item_data
            )

            response_200.append(response_200_item)

        return response_200

    if response.status_code == 400:
        response_400 = ProofError.from_dict(response.json())

        return response_400

    if response.status_code == 401:
        response_401 = cast(Any, None)
        return response_401

    if response.status_code == 404:
        response_404 = cast(Any, None)
        return response_404

    if response.status_code == 413:
        response_413 = cast(Any, None)
        return response_413

    if response.status_code == 429:
        response_429 = cast(Any, None)
        return response_429

    if response.status_code == 502:
        response_502 = ProofError.from_dict(response.json())

        return response_502

    if response.status_code == 503:
        response_503 = ProofError.from_dict(response.json())

        return response_503

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsCertifyBatchBody,
) -> Response[Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]]:
    """Publish a batch of test proofs

     Accepts an owner and up to 64 certificates containing manifest and junit. Returns an ordered array
    with an outcome or an error for each certificate. Every item uses the authenticated project and
    existing ownership and failure withdrawal rules.

    Args:
        body (PostV2ProofsCertifyBatchBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsCertifyBatchBody,
) -> Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item] | None:
    """Publish a batch of test proofs

     Accepts an owner and up to 64 certificates containing manifest and junit. Returns an ordered array
    with an outcome or an error for each certificate. Every item uses the authenticated project and
    existing ownership and failure withdrawal rules.

    Args:
        body (PostV2ProofsCertifyBatchBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]
    """

    return sync_detailed(
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsCertifyBatchBody,
) -> Response[Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]]:
    """Publish a batch of test proofs

     Accepts an owner and up to 64 certificates containing manifest and junit. Returns an ordered array
    with an outcome or an error for each certificate. Every item uses the authenticated project and
    existing ownership and failure withdrawal rules.

    Args:
        body (PostV2ProofsCertifyBatchBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsCertifyBatchBody,
) -> Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item] | None:
    """Publish a batch of test proofs

     Accepts an owner and up to 64 certificates containing manifest and junit. Returns an ordered array
    with an outcome or an error for each certificate. Every item uses the authenticated project and
    existing ownership and failure withdrawal rules.

    Args:
        body (PostV2ProofsCertifyBatchBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | ProofError | list[PostV2ProofsCertifyBatchResponse200Item]
    """

    return (
        await asyncio_detailed(
            client=client,
            body=body,
        )
    ).parsed
