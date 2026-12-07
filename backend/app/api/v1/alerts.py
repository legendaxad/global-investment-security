"""Price alert routes (prefix /alerts). Logic lives in app.services.alerts."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, MarketData, market_rate_limit
from app.schemas.features import AlertCreate, AlertOut, AlertsResponse, AlertUpdate
from app.services import alerts as service
from app.services.alerts import AlertView

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(market_rate_limit)])


def _out(view: AlertView) -> AlertOut:
    a = view.alert
    return AlertOut(
        id=a.id,
        symbol=view.symbol,
        condition=a.condition,
        threshold=float(a.threshold),
        channel=a.channel,
        cooldown_minutes=a.cooldown_minutes,
        is_active=a.is_active,
        last_triggered_at=a.last_triggered_at,
        created_at=a.created_at,
        current_price=view.current_price,
    )


@router.get("", response_model=AlertsResponse)
async def list_alerts(
    user: CurrentUser,
    db: DbSession,
    market: MarketData,
    active: Annotated[bool | None, Query(description="Only active (true) or inactive (false)")] = None,
) -> AlertsResponse:
    """Your alerts, newest first, with the current price of each symbol."""
    return AlertsResponse(items=[_out(v) for v in await service.list_alerts(db, user, market, active)])


@router.post("", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
async def create_alert(data: AlertCreate, user: CurrentUser, db: DbSession) -> AlertOut:
    """Create a price alert (max 20 active)."""
    view = await service.create_alert(
        db,
        user,
        symbol=data.symbol,
        condition=data.condition,
        threshold=data.threshold,
        channel=data.channel,
        cooldown_minutes=data.cooldown_minutes,
    )
    return _out(view)


@router.patch("/{alert_id}", response_model=AlertOut)
async def update_alert(alert_id: uuid.UUID, data: AlertUpdate, user: CurrentUser, db: DbSession) -> AlertOut:
    """Change the threshold, cooldown or active flag."""
    view = await service.update_alert(
        db,
        user,
        alert_id,
        threshold=data.threshold,
        cooldown_minutes=data.cooldown_minutes,
        is_active=data.is_active,
    )
    return _out(view)


@router.delete("/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert(alert_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    """Delete an alert."""
    await service.delete_alert(db, user, alert_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
