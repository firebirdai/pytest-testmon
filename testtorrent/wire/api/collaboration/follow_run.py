from http import HTTPStatus
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.collaboration_problem import CollaborationProblem
from ...types import UNSET, Response, Unset


def _get_kwargs(
    run: UUID,
    *,
    after: str | Unset = UNSET,
    last_event_id: str | Unset = UNSET,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}
    if not isinstance(last_event_id, Unset):
        headers["Last-Event-ID"] = last_event_id

    params: dict[str, Any] = {}

    params["after"] = after

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/v2/runs/{run}/events".format(
            run=quote(str(run), safe=""),
        ),
        "params": params,
    }

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> CollaborationProblem | str | None:
    if response.status_code == 200:
        response_200 = response.text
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
) -> Response[CollaborationProblem | str]:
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
    after: str | Unset = UNSET,
    last_event_id: str | Unset = UNSET,
) -> Response[CollaborationProblem | str]:
    """Follow a runs plan changes

     Open one SSE stream per controller. Last-Event-ID takes precedence over after. A plan event carries
    PlanEvent, activity carries ActivityEvent, terminal carries TerminalEvent, reset requests a fresh
    plan, and error carries CollaborationProblem.

    Args:
        run (UUID):
        after (str | Unset):
        last_event_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | str]
    """

    kwargs = _get_kwargs(
        run=run,
        after=after,
        last_event_id=last_event_id,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    run: UUID,
    *,
    client: AuthenticatedClient,
    after: str | Unset = UNSET,
    last_event_id: str | Unset = UNSET,
) -> CollaborationProblem | str | None:
    """Follow a runs plan changes

     Open one SSE stream per controller. Last-Event-ID takes precedence over after. A plan event carries
    PlanEvent, activity carries ActivityEvent, terminal carries TerminalEvent, reset requests a fresh
    plan, and error carries CollaborationProblem.

    Args:
        run (UUID):
        after (str | Unset):
        last_event_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | str
    """

    return sync_detailed(
        run=run,
        client=client,
        after=after,
        last_event_id=last_event_id,
    ).parsed


async def asyncio_detailed(
    run: UUID,
    *,
    client: AuthenticatedClient,
    after: str | Unset = UNSET,
    last_event_id: str | Unset = UNSET,
) -> Response[CollaborationProblem | str]:
    """Follow a runs plan changes

     Open one SSE stream per controller. Last-Event-ID takes precedence over after. A plan event carries
    PlanEvent, activity carries ActivityEvent, terminal carries TerminalEvent, reset requests a fresh
    plan, and error carries CollaborationProblem.

    Args:
        run (UUID):
        after (str | Unset):
        last_event_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CollaborationProblem | str]
    """

    kwargs = _get_kwargs(
        run=run,
        after=after,
        last_event_id=last_event_id,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    run: UUID,
    *,
    client: AuthenticatedClient,
    after: str | Unset = UNSET,
    last_event_id: str | Unset = UNSET,
) -> CollaborationProblem | str | None:
    """Follow a runs plan changes

     Open one SSE stream per controller. Last-Event-ID takes precedence over after. A plan event carries
    PlanEvent, activity carries ActivityEvent, terminal carries TerminalEvent, reset requests a fresh
    plan, and error carries CollaborationProblem.

    Args:
        run (UUID):
        after (str | Unset):
        last_event_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CollaborationProblem | str
    """

    return (
        await asyncio_detailed(
            run=run,
            client=client,
            after=after,
            last_event_id=last_event_id,
        )
    ).parsed
