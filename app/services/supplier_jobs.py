from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models import OrderStatus
from app.services.catalog import (
    SupplierNotification,
    claim_supplier_notification,
    finish_supplier_notification,
    list_reconcilable_supplier_orders,
    list_supplier_notifications,
    reconcile_supplier_order,
)
from app.suppliers.base import GiftCardSupplier

logger = logging.getLogger(__name__)


async def send_supplier_notification(bot: Bot, notification: SupplierNotification) -> None:
    claimed_at = await claim_supplier_notification(notification.order_id)
    if claimed_at is None:
        return
    title = (
        "✅ Seu pedido ficou pronto"
        if notification.status == OrderStatus.DELIVERED
        else "⚠️ Seu pedido foi reembolsado"
    )
    try:
        await bot.send_message(
            notification.telegram_id,
            f"<b>{title}</b>\n"
            f"Pedido: <code>{escape(notification.public_code)}</code>\n"
            f"Produto: {escape(notification.product_name)}\n\n"
            "Consulte o resultado em Meus pedidos.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="Meus pedidos", callback_data="home:orders")]
                ]
            ),
            protect_content=True,
        )
    except TelegramRetryAfter as exc:
        # Telegram explicitly rejected this request: a later attempt is safe.
        await finish_supplier_notification(
            notification.order_id,
            claimed_at,
            retry_at=datetime.now(UTC) + timedelta(seconds=max(1, exc.retry_after)),
        )
    except Exception as exc:
        # A timeout can mean Telegram accepted the message. Never replay it blindly.
        logger.warning(
            "Resultado incerto ao avisar sobre pedido %s (%s)",
            notification.public_code,
            type(exc).__name__,
        )
    else:
        await finish_supplier_notification(notification.order_id, claimed_at)


async def _notify_finished_orders(bot: Bot, supplier: GiftCardSupplier) -> None:
    for notification in await list_supplier_notifications(supplier):
        await send_supplier_notification(bot, notification)


async def run_supplier_reconciler(
    *, bot: Bot, supplier: GiftCardSupplier, interval_seconds: int
) -> None:
    while True:
        try:
            for public_code in await list_reconcilable_supplier_orders(supplier):
                try:
                    await reconcile_supplier_order(public_code, supplier)
                except Exception:
                    logger.exception("Falha ao conciliar pedido %s", public_code)
            await _notify_finished_orders(bot, supplier)
        except Exception:
            logger.exception("Falha no ciclo de conciliação de fornecedores")
        await asyncio.sleep(interval_seconds)
