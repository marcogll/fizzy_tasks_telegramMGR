"""
Fizzy <-> Telegram bot
======================

Comandos:
  /tarea   -> asistente guiado por botones para crear una card en Fizzy
              (elige board/proyecto -> columna/status -> título -> descripción)
  /status  -> lista cards de un board con botones inline para ver detalle
  /cancel  -> cancela cualquier flujo en curso

Requiere variables de entorno (ver .env.example):
  TELEGRAM_BOT_TOKEN
  FIZZY_BASE_URL        p.ej. https://app.fizzy.do
  FIZZY_ACCOUNT_SLUG    el slug/id numérico de tu cuenta en Fizzy
  FIZZY_API_TOKEN       personal access token (permission "write" para /tarea)

Instalar dependencias:
  pip install -r requirements.txt

Correr:
  python bot.py
"""

import logging
import os

from dotenv import load_dotenv
import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
FIZZY_BASE_URL = os.environ["FIZZY_BASE_URL"].rstrip("/")
FIZZY_ACCOUNT_SLUG = os.environ["FIZZY_ACCOUNT_SLUG"]
FIZZY_API_TOKEN = os.environ["FIZZY_API_TOKEN"]

# Opcional: restringe el bot a ciertos chat_id (tú y tu socia). Deja vacío
# ("") para permitir a cualquiera que tenga el link del bot.
ALLOWED_CHAT_IDS = {
    int(x) for x in os.environ.get("ALLOWED_CHAT_IDS", "").split(",") if x.strip()
}

logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s %(message)s", level=logging.INFO
)
log = logging.getLogger("fizzy_bot")

# Estados de conversación
(
    SELECT_BOARD,
    SELECT_COLUMN,
    ENTER_TITLE,
    ENTER_DESCRIPTION,
    ENTER_LINK,
    ASK_STEPS,
    ENTER_STEP,
    ASK_MORE_STEPS,
    SELECT_ASSIGNEE,
) = range(9)
STATUS_SELECT_BOARD, STATUS_SHOW_CARDS = range(10, 12)

CB_BOARD = "board:"
CB_COLUMN = "column:"
CB_SKIP_DESC = "skipdesc"
CB_SKIP_LINK = "skiplink"
CB_STEPS_YES = "stepsyes"
CB_STEPS_NO = "stepsno"
CB_STEP_MORE = "stepmore"
CB_STEP_DONE = "stepdone"
CB_ASSIGNEE = "assign:"
CB_SKIP_ASSIGN = "skipassign"
CB_CARD = "card:"
CB_BACK_BOARDS = "backboards"
CB_MORE_CARDS = "morecards"


# --------------------------------------------------------------------------
# Cliente HTTP para la API de Fizzy
# --------------------------------------------------------------------------

def _headers():
    return {
        "Authorization": f"Token {FIZZY_API_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


async def fizzy_get(path: str, params: dict | None = None) -> tuple[list | dict, str | None]:
    """GET a Fizzy. Devuelve (json, next_url) usando el header Link si existe."""
    url = f"{FIZZY_BASE_URL}/{FIZZY_ACCOUNT_SLUG}{path}"
    return await _fizzy_request(url, params=params)


async def fizzy_get_url(url: str) -> tuple[list | dict, str | None]:
    """GET usando una URL absoluta ya armada (para paginación)."""
    return await _fizzy_request(url)


async def _fizzy_request(url: str, params: dict | None = None) -> tuple[list | dict, str | None]:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, headers=_headers(), params=params)
        resp.raise_for_status()
        next_url = None
        link = resp.headers.get("link") or resp.headers.get("Link")
        if link:
            for part in link.split(","):
                if 'rel="next"' in part:
                    next_url = part.split(";")[0].strip().strip("<>")
        return resp.json(), next_url


async def fizzy_post(path: str, json: dict | None = None) -> httpx.Response:
    url = f"{FIZZY_BASE_URL}/{FIZZY_ACCOUNT_SLUG}{path}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, headers=_headers(), json=json)
        resp.raise_for_status()
        return resp


def _guard(update: Update) -> bool:
    if not ALLOWED_CHAT_IDS:
        return True
    return update.effective_chat and update.effective_chat.id in ALLOWED_CHAT_IDS


async def _reject(update: Update):
    if update.message:
        await update.message.reply_text("No tienes acceso a este bot.")
    elif update.callback_query:
        await update.callback_query.answer("No tienes acceso a este bot.", show_alert=True)


# --------------------------------------------------------------------------
# /tarea — crear una card
# --------------------------------------------------------------------------

async def tarea_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END

    try:
        boards, _ = await fizzy_get("/boards")
    except httpx.HTTPError as e:
        await update.message.reply_text(f"No pude leer los boards de Fizzy: {e}")
        return ConversationHandler.END

    if not boards:
        await update.message.reply_text("No hay boards disponibles en la cuenta.")
        return ConversationHandler.END

    context.user_data["boards"] = {b["id"]: b for b in boards}
    keyboard = [
        [InlineKeyboardButton(b["name"], callback_data=f"{CB_BOARD}{b['id']}")]
        for b in boards
    ]
    await update.message.reply_text(
        "¿En qué proyecto (board) va la tarea?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return SELECT_BOARD


async def tarea_board_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    board_id = query.data.removeprefix(CB_BOARD)
    board = context.user_data["boards"].get(board_id)
    context.user_data["new_card"] = {"board_id": board_id, "board_name": board["name"]}

    try:
        columns, _ = await fizzy_get(f"/boards/{board_id}/columns")
    except httpx.HTTPError as e:
        await query.edit_message_text(f"No pude leer las columnas: {e}")
        return ConversationHandler.END

    if not columns:
        await query.edit_message_text(
            f"El board '{board['name']}' no tiene columnas configuradas. "
            "Crea la card sin columna respondiendo con el título de la tarea:"
        )
        context.user_data["columns"] = {}
        return ENTER_TITLE

    context.user_data["columns"] = {c["id"]: c for c in columns}
    keyboard = [
        [InlineKeyboardButton(c["name"], callback_data=f"{CB_COLUMN}{c['id']}")]
        for c in columns
    ]
    await query.edit_message_text(
        f"Board: *{board['name']}*\n¿En qué columna (status)?",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )
    return SELECT_COLUMN


async def tarea_column_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    column_id = query.data.removeprefix(CB_COLUMN)
    column = context.user_data["columns"][column_id]
    context.user_data["new_card"]["column_id"] = column_id
    context.user_data["new_card"]["column_name"] = column["name"]

    await query.edit_message_text(
        f"Board: *{context.user_data['new_card']['board_name']}*\n"
        f"Columna: *{column['name']}*\n\n"
        "Escribe el título de la tarea:",
        parse_mode="Markdown",
    )
    return ENTER_TITLE


async def tarea_title_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END

    context.user_data["new_card"]["title"] = update.message.text.strip()
    context.user_data["new_card"]["steps"] = []
    keyboard = [[InlineKeyboardButton("Sin descripción ➡️", callback_data=CB_SKIP_DESC)]]
    await update.message.reply_text(
        "Perfecto. Ahora escribe la descripción de la tarea (o toca el botón para omitirla):",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return ENTER_DESCRIPTION


async def _ask_for_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton("Sin link ➡️", callback_data=CB_SKIP_LINK)]]
    text = "¿Algún link de referencia? Mándalo, o toca el botón para omitirlo:"
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    return ENTER_LINK


async def tarea_description_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END
    context.user_data["new_card"]["description"] = update.message.text.strip()
    return await _ask_for_link(update, context)


async def tarea_skip_description(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["new_card"]["description"] = ""
    return await _ask_for_link(update, context)


async def _ask_steps(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [
            InlineKeyboardButton("➕ Agregar steps", callback_data=CB_STEPS_YES),
            InlineKeyboardButton("No, crear ya ✅", callback_data=CB_STEPS_NO),
        ]
    ]
    text = "¿Quieres agregar steps (checklist) a la tarea?"
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    return ASK_STEPS


async def tarea_link_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END
    context.user_data["new_card"]["link"] = update.message.text.strip()
    return await _ask_steps(update, context)


async def tarea_skip_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["new_card"]["link"] = ""
    return await _ask_steps(update, context)


async def tarea_steps_yes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Escribe el primer step:")
    return ENTER_STEP


async def tarea_steps_no(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return await _ask_assignee(update, context)


async def tarea_step_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END
    context.user_data["new_card"]["steps"].append(update.message.text.strip())
    n = len(context.user_data["new_card"]["steps"])
    keyboard = [
        [
            InlineKeyboardButton("➕ Otro step", callback_data=CB_STEP_MORE),
            InlineKeyboardButton("Listo, crear ✅", callback_data=CB_STEP_DONE),
        ]
    ]
    await update.message.reply_text(
        f"Step {n} agregado. ¿Otro más?", reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return ASK_MORE_STEPS


async def tarea_step_more(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        f"Escribe el step {len(context.user_data['new_card']['steps']) + 1}:"
    )
    return ENTER_STEP


async def tarea_step_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return await _ask_assignee(update, context)


async def _ask_assignee(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        users, _ = await fizzy_get("/users")
    except httpx.HTTPError as e:
        log.warning("No se pudieron leer usuarios para asignar: %s", e)
        return await _create_card(update, context)

    active = [u for u in users if u.get("active")]
    if not active:
        return await _create_card(update, context)

    context.user_data["users"] = {u["id"]: u for u in active}
    keyboard = [
        [InlineKeyboardButton(u["name"], callback_data=f"{CB_ASSIGNEE}{u['id']}")]
        for u in active
    ]
    keyboard.append([InlineKeyboardButton("Sin asignar ➡️", callback_data=CB_SKIP_ASSIGN)])

    text = "¿Quieres asignar esta tarea a alguien?"
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    return SELECT_ASSIGNEE


async def tarea_assignee_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.data.removeprefix(CB_ASSIGNEE)
    user = context.user_data["users"].get(user_id)
    context.user_data["new_card"]["assignee_id"] = user_id
    context.user_data["new_card"]["assignee_name"] = user["name"] if user else "—"
    return await _create_card(update, context)


async def tarea_skip_assign(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["new_card"]["assignee_id"] = None
    return await _create_card(update, context)


async def _create_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = context.user_data["new_card"]

    description = data.get("description", "")
    link = data.get("link", "")
    if link:
        description = f"{description}\n\nReferencia: {link}".strip()

    payload = {"card": {"title": data["title"]}}
    if description:
        payload["card"]["description"] = description

    try:
        resp = await fizzy_post(f"/boards/{data['board_id']}/cards", json=payload)
    except httpx.HTTPError as e:
        text = f"❌ No pude crear la card: {e}"
        if update.message:
            await update.message.reply_text(text)
        else:
            await update.callback_query.edit_message_text(text)
        return ConversationHandler.END

    location = resp.headers.get("Location", "")
    card_number = None
    card_url = ""
    if location:
        # .../cards/03f5vaeq985....json  -> obtenemos el card recién creado por su Location
        try:
            card_json, _ = await fizzy_get_url(
                f"{FIZZY_BASE_URL}{location.removesuffix('.json')}"
                if not location.startswith("http")
                else location.removesuffix(".json")
            )
            card_number = card_json.get("number")
            card_url = card_json.get("url", "")
        except httpx.HTTPError:
            pass

    # Si eligieron columna, triage a esa columna
    column_id = data.get("column_id")
    if column_id and card_number:
        try:
            await fizzy_post(f"/cards/{card_number}/triage", json={"column_id": column_id})
        except httpx.HTTPError as e:
            log.warning("No se pudo triage la card recién creada: %s", e)

    # Crear steps, si los hay
    steps_created = 0
    if card_number:
        for step_content in data.get("steps", []):
            try:
                await fizzy_post(
                    f"/cards/{card_number}/steps", json={"step": {"content": step_content}}
                )
                steps_created += 1
            except httpx.HTTPError as e:
                log.warning("No se pudo crear el step '%s': %s", step_content, e)

    # Asignar responsable, si eligieron uno
    assignee_id = data.get("assignee_id")
    if assignee_id and card_number:
        try:
            await fizzy_post(f"/cards/{card_number}/assignments", json={"assignee_id": assignee_id})
        except httpx.HTTPError as e:
            log.warning("No se pudo asignar la card: %s", e)

    assignee_name = data.get("assignee_name")
    summary = (
        "✅ Tarea creada\n\n"
        f"*Board:* {data['board_name']}\n"
        f"*Columna:* {data.get('column_name', '—')}\n"
        f"*Título:* {data['title']}\n"
    )
    if assignee_name:
        summary += f"*Asignado a:* {assignee_name}\n"
    if link:
        summary += f"*Referencia:* {link}\n"
    if steps_created:
        summary += f"*Steps:* {steps_created}\n"
    if card_url:
        summary += f"\n{card_url}"

    if update.message:
        await update.message.reply_text(summary, parse_mode="Markdown")
    else:
        await update.callback_query.edit_message_text(summary, parse_mode="Markdown")

    context.user_data.pop("new_card", None)
    return ConversationHandler.END


async def tarea_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("new_card", None)
    log.info("tarea cancelada por chat %s", update.effective_chat.id if update.effective_chat else "?")
    await update.message.reply_text("Cancelado.")
    return ConversationHandler.END


# --------------------------------------------------------------------------
# /status — ver actividades / cards por proyecto
# --------------------------------------------------------------------------

async def status_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _guard(update):
        await _reject(update)
        return ConversationHandler.END

    try:
        boards, _ = await fizzy_get("/boards")
    except httpx.HTTPError as e:
        await update.message.reply_text(f"No pude leer los boards de Fizzy: {e}")
        return ConversationHandler.END

    if not boards:
        await update.message.reply_text("No hay boards disponibles.")
        return ConversationHandler.END

    context.user_data["boards"] = {b["id"]: b for b in boards}
    keyboard = [
        [InlineKeyboardButton(b["name"], callback_data=f"{CB_BOARD}{b['id']}")]
        for b in boards
    ]
    await update.message.reply_text(
        "¿De qué proyecto quieres ver el status?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return STATUS_SELECT_BOARD


def _card_line(card: dict) -> str:
    col = card.get("column", {}).get("name") if card.get("column") else (
        "Cerrada" if card.get("closed") else "Sin triage"
    )
    return f"#{card['number']} · {card['title']} · [{col}]"


async def _render_cards_page(query, context, cards, next_url, board_name):
    context.user_data["status_cards"] = {c["number"]: c for c in cards}
    context.user_data["status_next_url"] = next_url

    keyboard = [
        [InlineKeyboardButton(_card_line(c)[:60], callback_data=f"{CB_CARD}{c['number']}")]
        for c in cards
    ]
    nav_row = [InlineKeyboardButton("⬅️ Boards", callback_data=CB_BACK_BOARDS)]
    if next_url:
        nav_row.append(InlineKeyboardButton("Más ➡️", callback_data=CB_MORE_CARDS))
    keyboard.append(nav_row)

    text = f"*{board_name}* — {len(cards)} tareas abiertas:" if cards else f"*{board_name}* no tiene tareas abiertas."
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def status_board_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    board_id = query.data.removeprefix(CB_BOARD)
    board = context.user_data["boards"][board_id]
    context.user_data["status_board"] = board

    try:
        cards, next_url = await fizzy_get(
            "/cards", params={"board_ids[]": board_id, "indexed_by": "all"}
        )
    except httpx.HTTPError as e:
        await query.edit_message_text(f"No pude leer las cards: {e}")
        return ConversationHandler.END

    await _render_cards_page(query, context, cards, next_url, board["name"])
    return STATUS_SHOW_CARDS


async def status_more_cards(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    next_url = context.user_data.get("status_next_url")
    if not next_url:
        await query.answer("No hay más resultados.", show_alert=True)
        return STATUS_SHOW_CARDS
    cards, new_next = await fizzy_get_url(next_url)
    board_name = context.user_data["status_board"]["name"]
    await _render_cards_page(query, context, cards, new_next, board_name)
    return STATUS_SHOW_CARDS


async def status_back_to_boards(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    boards = context.user_data["boards"]
    keyboard = [
        [InlineKeyboardButton(b["name"], callback_data=f"{CB_BOARD}{b['id']}")]
        for b in boards.values()
    ]
    await query.edit_message_text(
        "¿De qué proyecto quieres ver el status?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return STATUS_SELECT_BOARD


async def status_card_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    number = int(query.data.removeprefix(CB_CARD))
    card = context.user_data["status_cards"].get(number)
    if not card:
        try:
            card, _ = await fizzy_get(f"/cards/{number}")
        except httpx.HTTPError as e:
            await query.edit_message_text(f"No pude leer la card #{number}: {e}")
            return STATUS_SHOW_CARDS

    col = card.get("column", {}).get("name") if card.get("column") else (
        "Cerrada" if card.get("closed") else "Sin triage"
    )
    assignees = ", ".join(a["name"] for a in card.get("assignees", [])) or "Sin asignar"
    tags = ", ".join(f"#{t}" for t in card.get("tags", [])) or "—"

    text = (
        f"*#{card['number']} · {card['title']}*\n\n"
        f"*Status/columna:* {col}\n"
        f"*Asignado a:* {assignees}\n"
        f"*Tags:* {tags}\n"
        f"*Última actividad:* {card.get('last_active_at', '—')}\n\n"
        f"{card.get('url', '')}"
    )
    keyboard = [[InlineKeyboardButton("⬅️ Boards", callback_data=CB_BACK_BOARDS)]]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    return STATUS_SHOW_CARDS


async def status_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log.info("status cancelado por chat %s", update.effective_chat.id if update.effective_chat else "?")
    await update.message.reply_text("Cancelado.")
    return ConversationHandler.END


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    tarea_conv = ConversationHandler(
        entry_points=[CommandHandler("tarea", tarea_start)],
        states={
            SELECT_BOARD: [CallbackQueryHandler(tarea_board_chosen, pattern=f"^{CB_BOARD}")],
            SELECT_COLUMN: [CallbackQueryHandler(tarea_column_chosen, pattern=f"^{CB_COLUMN}")],
            ENTER_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, tarea_title_received)],
            ENTER_DESCRIPTION: [
                CallbackQueryHandler(tarea_skip_description, pattern=f"^{CB_SKIP_DESC}$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, tarea_description_received),
            ],
            ENTER_LINK: [
                CallbackQueryHandler(tarea_skip_link, pattern=f"^{CB_SKIP_LINK}$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, tarea_link_received),
            ],
            ASK_STEPS: [
                CallbackQueryHandler(tarea_steps_yes, pattern=f"^{CB_STEPS_YES}$"),
                CallbackQueryHandler(tarea_steps_no, pattern=f"^{CB_STEPS_NO}$"),
            ],
            ENTER_STEP: [MessageHandler(filters.TEXT & ~filters.COMMAND, tarea_step_received)],
            ASK_MORE_STEPS: [
                CallbackQueryHandler(tarea_step_more, pattern=f"^{CB_STEP_MORE}$"),
                CallbackQueryHandler(tarea_step_done, pattern=f"^{CB_STEP_DONE}$"),
            ],
            SELECT_ASSIGNEE: [
                CallbackQueryHandler(tarea_assignee_chosen, pattern=f"^{CB_ASSIGNEE}"),
                CallbackQueryHandler(tarea_skip_assign, pattern=f"^{CB_SKIP_ASSIGN}$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", tarea_cancel)],
        name="tarea",
    )

    status_conv = ConversationHandler(
        entry_points=[CommandHandler("status", status_start)],
        states={
            STATUS_SELECT_BOARD: [CallbackQueryHandler(status_board_chosen, pattern=f"^{CB_BOARD}")],
            STATUS_SHOW_CARDS: [
                CallbackQueryHandler(status_card_chosen, pattern=f"^{CB_CARD}"),
                CallbackQueryHandler(status_more_cards, pattern=f"^{CB_MORE_CARDS}$"),
                CallbackQueryHandler(status_back_to_boards, pattern=f"^{CB_BACK_BOARDS}$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", status_cancel)],
        name="status",
    )

    app.add_handler(tarea_conv)
    app.add_handler(status_conv)

    log.info("Bot arrancando (polling)...")
    app.run_polling()


if __name__ == "__main__":
    main()
