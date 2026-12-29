
import os
import logging
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

logging.basicConfig(level=logging.INFO)
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

TIMEFRAMES = ["5 секунд", "15 секунд", "30 секунд"]
ASSETS = [
    "EUR/USD",
    "GBP/USD",
    "USD/JPY",
    "AUD/USD",
    "EUR/GBP",
    "OTC",
]

def main_menu():
    keyboard = [
        [InlineKeyboardButton("📊 Отримати сигнал", callback_data="signal")],
        [InlineKeyboardButton("⏱ Таймфрейм", callback_data="time")],
        [InlineKeyboardButton("💱 Вибрати актив", callback_data="asset")],
        [InlineKeyboardButton("ℹ️ Статус бота", callback_data="status")],
    ]
    return InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["timeframe"] = "5 секунд"
    context.user_data["asset"] = "EUR/USD"

    await update.message.reply_text(
        "🤖 Вітаю! Це Kos Pocket AI.\n\n"
        "Бот готується до аналізу ринку.\n"
        "Обери потрібну дію в меню нижче.",
        reply_markup=main_menu(),
    )

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "signal":
        timeframe = context.user_data.get("timeframe", "5 секунд")
        asset = context.user_data.get("asset", "EUR/USD")

        await query.edit_message_text(
            f"📊 Kos Pocket AI\n\n"
            f"Актив: {asset}\n"
            f"Таймфрейм: {timeframe}\n\n"
            "⏳ WAIT — очікуємо підключення реальних котирувань.\n\n"
            "Сигнал BUY або SELL поки не формується, "
            "оскільки джерело ринкових даних ще не підключене.",
            reply_markup=main_menu(),
        )

    elif query.data == "time":
        keyboard = [
            [InlineKeyboardButton(t, callback_data=f"time_{i}")]
            for i, t in enumerate(TIMEFRAMES)
        ]
        keyboard.append(
            [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
        )
        await query.edit_message_text(
            "⏱ Обери таймфрейм:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    elif query.data.startswith("time_"):
        index = int(query.data.split("_")[1])
        context.user_data["timeframe"] = TIMEFRAMES[index]
        await query.edit_message_text(
            f"✅ Таймфрейм: {TIMEFRAMES[index]}",
            reply_markup=main_menu(),
        )

    elif query.data == "asset":
        keyboard = [
            [InlineKeyboardButton(a, callback_data=f"asset_{i}")]
            for i, a in enumerate(ASSETS)
        ]
        keyboard.append(
            [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
        )
        await query.edit_message_text(
            "💱 Обери актив:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    elif query.data.startswith("asset_"):
        index = int(query.data.split("_")[1])
        context.user_data["asset"] = ASSETS[index]
        await query.edit_message_text(
            f"✅ Актив: {ASSETS[index]}",
            reply_markup=main_menu(),
        )

    elif query.data == "status":
        await query.edit_message_text(
            "🤖 Kos Pocket AI\n\n"
            "Статус: працює в тестовому режимі.\n"
            "Котирування: не підключені.\n"
            "Автоматичні угоди: вимкнені.",
            reply_markup=main_menu(),
        )

    elif query.data == "back":
        await query.edit_message_text(
            "Головне меню:",
            reply_markup=main_menu(),
        )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Команди:\n/start — головне меню\n/help — допомога"
    )

def main():
    if not TOKEN:
        raise RuntimeError("Не задано TELEGRAM_BOT_TOKEN")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CallbackQueryHandler(buttons))
    app.run_polling()

if __name__ == "__main__":
    main()
