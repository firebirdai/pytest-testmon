from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.collaboration_problem import CollaborationProblem
from ...models.plan_snapshot import PlanSnapshot
from ...models.read_plan_state import ReadPlanState
from ...types import UNSET, Response, Unset


def _get_kwargs(
    run: UUID,
    *,
    since: str | Unset = UNSET,
    limit: int | Unset = 50,
    start: str | Unset = UNSET,
    cursor: str | Unset = UNSET,
    state: ReadPlanState | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}
    if not isinstance(if_none_match, Unset):
        headers["If-None-Match"] = if_none_match

    params: dict[str, Any] = {}

    params["since"] = since

    params["limit"] = limit

    params["start"] = start

    params["cursor"] = cursor

    json_state: str | Unset = UNSET
    if not isinstance(state, Unset):
        json_state = state.value

    params["state"] = json_state

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/v2/runs/{run}/plan".format(
            run=quote(str(run), safe=""),
        ),
        "params": params,
    }

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | CollaborationProblem | PlanSnapshot | None:
    if response.status_code == 200:
        response_200 = PlanSnapshot.from_dict(response.json())

        return response_200

    if response.status_code == 304:
        response_304 = cast(Any, None)
        return response_304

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
) -> Response[Any | CollaborationProblem | PlanSnapshot]:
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
    since: str | Unset = UNSET,
    limit: int | Unset = 50,
    start: str | Unset = UNSET,
    cursor: str | Unset = UNSET,
    state: ReadPlanState | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | CollaborationProblem | PlanSnapshot]:
    """Read a consistent plan page

     Initial pages contain the current work. Since a version, pages contain changed fragments and
    removals. The returned event cursor belongs to the same snapshot.

    Args:
        run (UUID):
        since (str | Unset):
        limit (int | Unset):  Default: 50.
        start (str | Unset):
        cursor (str | Unset):
        state (ReadPlanState | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | CollaborationProblem | PlanSnapshot]
    """

    kwargs = _get_kwargs(
        run=run,
        since=since,
        limit=limit,
        start=start,
        cursor=cursor,
        state=state,
        if_none_match=if_none_match,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    run: UUID,
    *,
    client: AuthenticatedClient,
    since: str | Unset = UNSET,
    limit: int | Unset = 50,
    start: str | Unset = UNSET,
    cursor: str | Unset = UNSET,
    state: ReadPlanState | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | CollaborationProblem | PlanSnapshot | None:
    """Read a consistent plan page

     Initial pages contain the current work. Since a version, pages contain changed fragments and
    removals. The returned event cursor belongs to the same snapshot.

    Args:
        run (UUID):
        since (str | Unset):
        limit (int | Unset):  Default: 50.
        start (str | Unset):
        cursor (str | Unset):
        state (ReadPlanState | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | CollaborationProblem | PlanSnapshot
    """

    return sync_detailed(
        run=run,
        client=client,
        since=since,
        limit=limit,
        start=start,
        cursor=cursor,
        state=state,
        if_none_match=if_none_match,
    ).parsed


async def asyncio_detailed(
    run: UUID,
    *,
    client: AuthenticatedClient,
    since: str | Unset = UNSET,
    limit: int | Unset = 50,
    start: str | Unset = UNSET,
    cursor: str | Unset = UNSET,
    state: ReadPlanState | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | CollaborationProblem | PlanSnapshot]:
    """Read a consistent plan page

     Initial pages contain the current work. Since a version, pages contain changed fragments and
    removals. The returned event cursor belongs to the same snapshot.

    Args:
        run (UUID):
        since (str | Unset):
        limit (int | Unset):  Default: 50.
        start (str | Unset):
        cursor (str | Unset):
        state (ReadPlanState | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | CollaborationProblem | PlanSnapshot]
    """

    kwargs = _get_kwargs(
        run=run,
        since=since,
        limit=limit,
        start=start,
        cursor=cursor,
        state=state,
        if_none_match=if_none_match,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    run: UUID,
    *,
    client: AuthenticatedClient,
    since: str | Unset = UNSET,
    limit: int | Unset = 50,
    start: str | Unset = UNSET,
    cursor: str | Unset = UNSET,
    state: ReadPlanState | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | CollaborationProblem | PlanSnapshot | None:
    """Read a consistent plan page

     Initial pages contain the current work. Since a version, pages contain changed fragments and
    removals. The returned event cursor belongs to the same snapshot.

    Args:
        run (UUID):
        since (str | Unset):
        limit (int | Unset):  Default: 50.
        start (str | Unset):
        cursor (str | Unset):
        state (ReadPlanState | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | CollaborationProblem | PlanSnapshot
    """

    return (
        await asyncio_detailed(
            run=run,
            client=client,
            since=since,
            limit=limit,
            start=start,
            cursor=cursor,
            state=state,
            if_none_match=if_none_match,
        )
    ).parsed
