from http import HTTPStatus
from typing import Any, cast

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.post_v2_proofs_lookup_body import PostV2ProofsLookupBody
from ...models.post_v2_proofs_lookup_response_200_item import (
    PostV2ProofsLookupResponse200Item,
)
from ...models.proof_error import ProofError
from ...types import Response


def _get_kwargs(
    *,
    body: PostV2ProofsLookupBody,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v2/proofs/lookup",
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | ProofError | list[PostV2ProofsLookupResponse200Item] | None:
    if response.status_code == 200:
        response_200 = []
        _response_200 = response.json()
        for response_200_item_data in _response_200:
            response_200_item = PostV2ProofsLookupResponse200Item.from_dict(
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

    if response.status_code == 403:
        response_403 = ProofError.from_dict(response.json())

        return response_403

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
) -> Response[Any | ProofError | list[PostV2ProofsLookupResponse200Item]]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsLookupBody,
) -> Response[Any | ProofError | list[PostV2ProofsLookupResponse200Item]]:
    """Find published proofs by input manifest

     Accepts a batch of manifests and returns the fingerprint and current evidence for each input in
    order. Evidence is null for an absent or withdrawn proof. The reader's project must have a
    configured binding.

    Args:
        body (PostV2ProofsLookupBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | ProofError | list[PostV2ProofsLookupResponse200Item]]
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
    body: PostV2ProofsLookupBody,
) -> Any | ProofError | list[PostV2ProofsLookupResponse200Item] | None:
    """Find published proofs by input manifest

     Accepts a batch of manifests and returns the fingerprint and current evidence for each input in
    order. Evidence is null for an absent or withdrawn proof. The reader's project must have a
    configured binding.

    Args:
        body (PostV2ProofsLookupBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | ProofError | list[PostV2ProofsLookupResponse200Item]
    """

    return sync_detailed(
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsLookupBody,
) -> Response[Any | ProofError | list[PostV2ProofsLookupResponse200Item]]:
    """Find published proofs by input manifest

     Accepts a batch of manifests and returns the fingerprint and current evidence for each input in
    order. Evidence is null for an absent or withdrawn proof. The reader's project must have a
    configured binding.

    Args:
        body (PostV2ProofsLookupBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | ProofError | list[PostV2ProofsLookupResponse200Item]]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    *,
    client: AuthenticatedClient,
    body: PostV2ProofsLookupBody,
) -> Any | ProofError | list[PostV2ProofsLookupResponse200Item] | None:
    """Find published proofs by input manifest

     Accepts a batch of manifests and returns the fingerprint and current evidence for each input in
    order. Evidence is null for an absent or withdrawn proof. The reader's project must have a
    configured binding.

    Args:
        body (PostV2ProofsLookupBody):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | ProofError | list[PostV2ProofsLookupResponse200Item]
    """

    return (
        await asyncio_detailed(
            client=client,
            body=body,
        )
    ).parsed
