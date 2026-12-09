from __future__ import annotations

import secrets
import uuid
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.bot.keyboards import catalog_keyboard
from app.bot.presentation import (
    BALANCE_BUTTON,
    CATALOG_BUTTON,
    LEGACY_CATALOG_BUTTON,
    LEGACY_ORDERS_BUTTON,
    ORDERS_BUTTON,
)
from app.models import OrderStatus
from app.money import format_brl
from app.services.catalog import (
    InsufficientBalance,
    OutOfStock,
    ProductUnavailable,
    SupplierNotification,
    TermsRequired,
    UserBlocked,
    get_catalog_item,
    list_catalog,
    list_user_orders,
    purchase_product,
    reveal_order,
)
from app.services.supplier_jobs import send_supplier_notification
from app.suppliers.base import GiftCardSupplier

router = Router(name="catalog")

ORDER_ICONS = {
    OrderStatus.DELIVERED: "✅",
    OrderStatus.REFUNDED: "↩️",
    OrderStatus.PROCESSING: "⏳",
    OrderStatus.REVIEW: "⚠️",
    OrderStatus.DISPUTED: "⚠️",
}


async def show_catalog(message: Message, *, edit: bool = False) -> None:
    items = await list_catalog()
    if not items:
        text = "🔄 <b>Catálogo em atualização</b>\nVolte em alguns minutos."
        if edit:
            await message.edit_text(text)
        else:
            await message.answer(text)
        return
    text = (
        "🛍️ <b>Catálogo Architect Store</b>\n\n"
        "Escolha um produto para ver detalhes, preço e disponibilidade."
    )
    keyboard = catalog_keyboard(items)
    if edit:
        await message.edit_text(text, reply_markup=keyboard)
    else:
        await message.answer(text, reply_markup=keyboard)


@router.message(Command("catalogo"))
@router.message(F.text.in_({CATALOG_BUTTON, LEGACY_CATALOG_BUTTON}))
async def catalog(message: Message) -> None:
    await show_catalog(message)


@router.callback_query(F.data == "home:catalog")
async def catalog_from_home(callback: CallbackQuery) -> None:
    if callback.message:
        await show_catalog(callback.message)
    await callback.answer()


@router.callback_query(F.data == "catalog:back")
async def catalog_back(callback: CallbackQuery) -> None:
    if callback.message:
        await show_catalog(callback.message, edit=True)
    await callback.answer()


@router.callback_query(F.data.startswith("product:"))
async def product_details(callback: CallbackQuery) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Produto inválido", show_alert=True)
        return
    item = await get_catalog_item(product_id)
    if item is None:
        await callback.answer("Produto indisponível", show_alert=True)
        return
    nonce = secrets.token_hex(4)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✓ Comprar agora · {format_brl(item.price_cents)}",
                    callback_data=f"buy:{item.id}:{nonce}",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="‹ Voltar ao catálogo",
                    callback_data="catalog:back",
                    style="primary",
                )
            ],
        ]
    )
    if callback.message:
        await callback.message.edit_text(
            f"🎁 <b>{escape(item.name)}</b>\n\n"
            f"{escape(item.description, quote=False)}\n\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"💳 <b>Preço:</b> {format_brl(item.price_cents)}\n"
            f"⚡ <b>Entrega:</b> automática\n"
            f"🟢 <b>Disponibilidade:</b> {item.availability_label}\n"
            "🔐 <b>Proteção:</b> entrega exibida somente ao comprador\n\n"
            "Ao confirmar, o valor será debitado uma única vez. Pedidos pendentes "
            "entram em conciliação automática.",
            reply_markup=keyboard,
        )
    await callback.answer()


@router.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery, giftcard_supplier: GiftCardSupplier | None) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Compra inválida", show_alert=True)
        return
    try:
        product_id = int(parts[1])
    except ValueError:
        await callback.answer("Produto inválido", show_alert=True)
        return
    idempotency_key = f"tg:{callback.from_user.id}:{product_id}:{parts[2]}"
    await callback.answer("Processando…")
    try:
        result = await purchase_product(
            telegram_id=callback.from_user.id,
            product_id=product_id,
            idempotency_key=idempotency_key,
            supplier=giftcard_supplier,
        )
    except InsufficientBalance as exc:
        if callback.message:
            missing = exc.price_cents - exc.balance_cents
            await callback.message.answer(
                f"Saldo insuficiente. Faltam <b>{format_brl(missing)}</b>. "
                f"Use <b>{BALANCE_BUTTON}</b> para adicionar crédito via Pix."
            )
        return
    except OutOfStock:
        if callback.message:
            await callback.message.answer("Esse produto acabou de esgotar.")
        return
    except TermsRequired:
        if callback.message:
            await callback.message.answer("Use /start e aceite os termos antes da compra.")
        return
    except (ProductUnavailable, UserBlocked) as exc:
        if callback.message:
            await callback.message.answer(escape(str(exc)))
        return

    if callback.message:
        if callback.message.reply_markup:
            await callback.message.edit_reply_markup(reply_markup=None)
        if result.supplier_fulfillment and result.status in {
            OrderStatus.DELIVERED,
            OrderStatus.REFUNDED,
        }:
            await send_supplier_notification(
                callback.bot,
                SupplierNotification(
                    telegram_id=callback.from_user.id,
                    order_id=result.order_id,
                    public_code=result.public_code,
                    product_name=result.product_name,
                    status=result.status,
                ),
            )
            return
        repeated = "\n<i>Esta compra já havia sido concluída.</i>" if result.repeated else ""
        if result.status == OrderStatus.REFUNDED:
            await callback.message.answer(
                f"⚠️ <b>Compra não concluída</b>\n"
                f"Pedido: <code>{result.public_code}</code>\n"
                f"O fornecedor rejeitou a operação e o valor voltou automaticamente.\n"
                f"Saldo: <b>{format_brl(result.balance_cents)}</b>"
            )
            return
        if result.status in {OrderStatus.PROCESSING, OrderStatus.REVIEW}:
            await callback.message.answer(
                f"⏳ <b>Pedido em processamento</b>\n"
                f"Pedido: <code>{result.public_code}</code>\n"
                f"Produto: {escape(result.product_name)}\n"
                f"Saldo restante: <b>{format_brl(result.balance_cents)}</b>\n\n"
                "A compra não será repetida. Estamos conciliando com o fornecedor; "
                f"acompanhe em <b>{ORDERS_BUTTON}</b> ou abra um chamado se demorar."
            )
            return
        await callback.message.answer(
            f"✅ <b>Compra concluída</b>\n"
            f"Pedido: <code>{result.public_code}</code>\n"
            f"Produto: {escape(result.product_name)}\n"
            f"Saldo restante: <b>{format_brl(result.balance_cents)}</b>{repeated}\n\n"
            "A entrega será enviada na próxima mensagem.",
        )
        if result.delivery:
            await callback.message.answer(
                result.delivery,
                parse_mode=None,
                protect_content=True,
            )
        await callback.message.answer(
            "Guarde os dados em local seguro. Em caso de problema, abra um chamado.",
        )


@router.message(Command("compras"))
@router.message(F.text.in_({ORDERS_BUTTON, LEGACY_ORDERS_BUTTON}))
async def purchases(message: Message) -> None:
    if message.from_user is None:
        return
    await show_purchases(message, telegram_id=message.from_user.id)


async def show_purchases(message: Message, *, telegram_id: int) -> None:
    orders = await list_user_orders(telegram_id)
    if not orders:
        await message.answer("Você ainda não fez nenhuma compra.")
        return
    rows = [
        [
            InlineKeyboardButton(
                text=(
                    f"{ORDER_ICONS.get(order.status, '⏳')} "
                    f"{order.public_code} · {order.product_name}"
                ),
                callback_data=f"order:{order.id.hex}",
            )
        ]
        for order in orders
    ]
    await message.answer(
        "📦 <b>Seus pedidos recentes</b>\n\n"
        "Toque em um pedido para consultar o status e visualizar a entrega:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data == "home:orders")
async def purchases_from_home(callback: CallbackQuery) -> None:
    if callback.message:
        await show_purchases(callback.message, telegram_id=callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("order:"))
async def order_reveal(callback: CallbackQuery) -> None:
    try:
        order_id = uuid.UUID(hex=(callback.data or "").split(":", 1)[1])
        result = await reveal_order(callback.from_user.id, order_id)
    except (ValueError, IndexError, LookupError):
        await callback.answer("Pedido não encontrado", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            f"<b>{result.public_code} · {escape(result.product_name)}</b>"
        )
        if result.status == OrderStatus.REFUNDED:
            await callback.message.answer(
                "Esta compra foi reembolsada. O crédito já voltou para seu saldo."
            )
            return
        if result.status in {OrderStatus.PROCESSING, OrderStatus.REVIEW} or not result.delivery:
            await callback.message.answer(
                "O fornecedor ainda está processando este pedido. Não faça outra compra "
                "do mesmo item; a conciliação preserva seu pagamento."
            )
            return
        await callback.message.answer(
            result.delivery,
            parse_mode=None,
            protect_content=True,
        )
