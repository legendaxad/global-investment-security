"""Paper trading notifications (order filled / rejected / expired) in en, uz, ko, ru.

Stored on Notification.data as {"type": "paper_fill", "v": 1, ...} (see app.services.paper._notify)
and rendered in the user's language at send time. Every message says it is a simulation.
"""

from decimal import Decimal, InvalidOperation
from typing import Any

DEFAULT_LANGUAGE = "en"

TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "title": "Paper trade · simulation",
        "buy": "Bought",
        "sell": "Sold",
        "filled": "{action} {qty} {symbol} at {price} (virtual). Amount {amount}, fee {fee}.",
        "pnl": " Realized P&L {pnl}.",
        "rejected": "Your {side} order for {qty} {symbol} was rejected: {reason}.",
        "expired": "Your {side} order for {qty} {symbol} expired: no fresh price within the time limit.",
        "side_buy": "buy",
        "side_sell": "sell",
        "insufficient_cash": "not enough virtual cash at fill time",
        "insufficient_shares": "not enough shares",
        "position_limit": "too many different stocks",
        "other": "it could not be filled",
        "footer": "Virtual money only. No real trade was made.",
    },
    "uz": {
        "title": "Virtual savdo · simulyatsiya",
        "buy": "Sotib olindi",
        "sell": "Sotildi",
        "filled": "{action}: {qty} ta {symbol}, narxi {price} (virtual). Summa {amount}, komissiya {fee}.",
        "pnl": " Amalga oshgan foyda/zarar {pnl}.",
        "rejected": "{qty} ta {symbol} uchun {side} buyrug‘ingiz rad etildi: {reason}.",
        "expired": "{qty} ta {symbol} uchun {side} buyrug‘ingiz muddati tugadi: vaqtida yangi narx bo‘lmadi.",
        "side_buy": "sotib olish",
        "side_sell": "sotish",
        "insufficient_cash": "bajarilish vaqtida virtual pul yetmadi",
        "insufficient_shares": "aksiyalar yetarli emas",
        "position_limit": "turli aksiyalar soni juda ko‘p",
        "other": "bajarib bo‘lmadi",
        "footer": "Faqat virtual pul. Haqiqiy savdo amalga oshirilmadi.",
    },
    "ko": {
        "title": "모의 거래 · 시뮬레이션",
        "buy": "매수",
        "sell": "매도",
        "filled": "{symbol} {qty}주 {action} 체결, 가격 {price} (가상). 금액 {amount}, 수수료 {fee}.",
        "pnl": " 실현 손익 {pnl}.",
        "rejected": "{symbol} {qty}주 {side} 주문이 거부되었습니다: {reason}.",
        "expired": "{symbol} {qty}주 {side} 주문이 만료되었습니다: 제한 시간 내에 최신 가격이 없었습니다.",
        "side_buy": "매수",
        "side_sell": "매도",
        "insufficient_cash": "체결 시점에 가상 현금이 부족했습니다",
        "insufficient_shares": "보유 주식이 부족합니다",
        "position_limit": "보유 종목 수가 너무 많습니다",
        "other": "체결할 수 없었습니다",
        "footer": "가상 머니 전용입니다. 실제 거래는 이루어지지 않았습니다.",
    },
    "ru": {
        "title": "Учебная сделка · симуляция",
        "buy": "Куплено",
        "sell": "Продано",
        "filled": "{action}: {qty} {symbol} по {price} (виртуально). Сумма {amount}, комиссия {fee}.",
        "pnl": " Реализованный результат {pnl}.",
        "rejected": "Ваша заявка на {side} {qty} {symbol} отклонена: {reason}.",
        "expired": "Ваша заявка на {side} {qty} {symbol} истекла: не было свежей цены за отведённое время.",
        "side_buy": "покупку",
        "side_sell": "продажу",
        "insufficient_cash": "в момент исполнения не хватило виртуальных денег",
        "insufficient_shares": "недостаточно акций",
        "position_limit": "слишком много разных акций",
        "other": "её не удалось исполнить",
        "footer": "Только виртуальные деньги. Реальная сделка не совершалась.",
    },
}


def is_paper(data: dict[str, Any] | None) -> bool:
    return isinstance(data, dict) and data.get("type") == "paper_fill"


def _lang(language: str | None) -> str:
    return language if language in TEMPLATES else DEFAULT_LANGUAGE


def _money(value: Any, signed: bool = False) -> str:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return "?"
    if signed:
        sign = "+" if amount >= 0 else "-"
        return f"{sign}${abs(amount):,.2f}"
    return f"${amount:,.2f}"


def title(language: str | None) -> str:
    return TEMPLATES[_lang(language)]["title"]


def render_paper(data: dict[str, Any], language: str | None) -> str:
    """The message body (plain text; the sender escapes it), ending with the simulation footer."""
    t = TEMPLATES[_lang(language)]
    side = "sell" if data.get("side") == "sell" else "buy"
    values = {"symbol": str(data.get("symbol", "?")), "qty": int(data.get("qty") or 0),
              "side": t[f"side_{side}"], "action": t[side]}
    status = data.get("status")
    if status == "filled":
        body = t["filled"].format(price=_money(data.get("price")), amount=_money(data.get("amount")),
                                  fee=_money(data.get("fee")), **values)
        if side == "sell" and data.get("realized_pnl") is not None:
            body += t["pnl"].format(pnl=_money(data.get("realized_pnl"), signed=True))
    elif status == "expired":
        body = t["expired"].format(**values)
    else:
        reason = str(data.get("reason") or "other")
        body = t["rejected"].format(reason=t.get(reason, t["other"]) if reason in (
            "insufficient_cash", "insufficient_shares", "position_limit") else t["other"], **values)
    return f"{body} {t['footer']}"
