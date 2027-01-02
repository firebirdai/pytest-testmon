from http import HTTPStatus
from typing import Any

import httpx2

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.problem import Problem
from ...models.publish_request import PublishRequest
from ...models.publish_response import PublishResponse
from ...types import Response


def _get_kwargs(
    *,
    body: PublishRequest,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/publish",
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx2.Response
) -> Problem | PublishResponse | None:
    if response.status_code == 200:
        response_200 = PublishResponse.from_dict(response.json())

        return response_200

    if response.status_code == 400:
        response_400 = Problem.from_dict(response.json())

        return response_400

    if response.status_code == 503:
        response_503 = Problem.from_dict(response.json())

        return response_503

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx2.Response
) -> Response[Problem | PublishResponse]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient | Client,
    body: PublishRequest,
) -> Response[Problem | PublishResponse]:
    """Record finished verdicts. Repeating a publish adds nothing.

    Args:
        body (PublishRequest):  Example: {'job': 'job-1', 'proofs': [{'test':
            'tests/test_cart.py::test_total', 'fingerprint': 'f1', 'verdict': 'passed', 'record':
            'r1'}], 'shared': {'h1': 'common'}}.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Problem | PublishResponse]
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
    client: AuthenticatedClient | Client,
    body: PublishRequest,
) -> Problem | PublishResponse | None:
    """Record finished verdicts. Repeating a publish adds nothing.

    Args:
        body (PublishRequest):  Example: {'job': 'job-1', 'proofs': [{'test':
            'tests/test_cart.py::test_total', 'fingerprint': 'f1', 'verdict': 'passed', 'record':
            'r1'}], 'shared': {'h1': 'common'}}.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Problem | PublishResponse
    """

    return sync_detailed(
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient | Client,
    body: PublishRequest,
) -> Response[Problem | PublishResponse]:
    """Record finished verdicts. Repeating a publish adds nothing.

    Args:
        body (PublishRequest):  Example: {'job': 'job-1', 'proofs': [{'test':
            'tests/test_cart.py::test_total', 'fingerprint': 'f1', 'verdict': 'passed', 'record':
            'r1'}], 'shared': {'h1': 'common'}}.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Problem | PublishResponse]
    """

    kwargs = _get_kwargs(
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    *,
    client: AuthenticatedClient | Client,
    body: PublishRequest,
) -> Problem | PublishResponse | None:
    """Record finished verdicts. Repeating a publish adds nothing.

    Args:
        body (PublishRequest):  Example: {'job': 'job-1', 'proofs': [{'test':
            'tests/test_cart.py::test_total', 'fingerprint': 'f1', 'verdict': 'passed', 'record':
            'r1'}], 'shared': {'h1': 'common'}}.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Problem | PublishResponse
    """

    return (
        await asyncio_detailed(
            client=client,
            body=body,
        )
    ).parsed
