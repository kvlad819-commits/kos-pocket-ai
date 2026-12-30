
import os
import json
import logging
import asyncio
import urllib.request
import urllib.parse
import urllib.error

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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger(__name__)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
API_KEY = os.getenv("OTCHARTS_API_KEY")

BASE_URL = "https://otcharts.com"
VENUE = "otc"

TIMEFRAMES = {
    "5 секунд": 5,
    "15 секунд": 15,
    "30 секунд": 30,
}

def api_get(endpoint, params=None):
    if not API_KEY:
        raise RuntimeError("Не задано OTCHARTS_API_KEY")

    query = urllib.parse.urlencode(params or {})
    url = f"{BASE_URL}{endpoint}"
    if query:
        url += "?" + query

    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "User-Agent": "KosPocketAI/1.0",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OTCharts HTTP {e.code}: {detail[:300]}")
    except Exception as e:
        raise RuntimeError(f"Помилка API: {e}")

def load_symbols():
    data = api_get("/v1/symbols", {"venue": VENUE})
    symbols = data.get("symbols", [])

    # Показуємо не більше п'яти доступних інструментів.
    available = [
        item for item in symbols
        if item.get("open") is not False
    ][:5]

    if not available:
        raise RuntimeError("OTCharts не повернув доступних активів")

    return available

def ema(values, period):
    if len(values) < period:
        return None

    result = sum(values[:period]) / period
    multiplier = 2 / (period + 1)

    for value in values[period:]:
        result = value * multiplier + result * (1 - multiplier)

    return result

def rsi(values, period=14):
    if len(values) < period + 1:
        return None

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        avg_gain = (
            avg_gain * (period - 1) + gains[i]
        ) / period
        avg_loss = (
            avg_loss * (period - 1) + losses[i]
        ) / period

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def analyze_market(candles):
    # Не використовуємо незакриту останню свічку,
    # якщо API позначив її як таку.
    if candles and candles[-1].get("closed") is False:
        candles = candles[:-1]

    if len(candles) < 25:
        return None

    closes = [float(c["close"]) for c in candles]

    fast = ema(closes, 9)
    slow = ema(closes, 21)
    current_rsi = rsi(closes, 14)
    price = closes[-1]

    if fast is None or slow is None or current_rsi is None:
        return None

    if fast > slow and price > fast and 50 < current_rsi < 68:
        signal = "CALL 🟢"
        reason = "EMA 9 вище EMA 21, RSI підтверджує висхідний рух"

    elif fast < slow and price < fast and 32 < current_rsi < 50:
        signal = "PUT 🔴"
        reason = "EMA 9 нижче EMA 21, RSI підтверджує низхідний рух"

    else:
        signal = "WAIT 🟡"
        reason = "Умови для входу не підтверджені"

    return {
        "signal": signal,
        "reason": reason,
        "price": price,
        "ema9": fast,
        "ema21": slow,
        "rsi": current_rsi,
        "bars": len(candles),
    }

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

    await update.message.reply_text(
        "🤖 Вітаю! Це Kos Pocket AI.\n\n"
        "Джерело: OTCharts / Pocket Option OTC\n"
        "Автоматичні угоди: вимкнені.\n\n"
        "Обери дію:",
        reply_markup=main_menu(),
    )

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "signal":
        timeframe = context.user_data.get("timeframe", "5 секунд")
        symbol = context.user_data.get("symbol")

        if not symbol:
            await query.edit_message_text(
                "Спочатку обери актив.",
                reply_markup=main_menu(),
            )
            return

        await query.edit_message_text(
            "⏳ Отримую свічки та аналізую ринок..."
        )

        try:
            tf = TIMEFRAMES[timeframe]

            data = await asyncio.to_thread(
                api_get,
                "/v1/candles",
                {
                    "venue": VENUE,
                    "symbol": symbol,
                    "tf": tf,
                    "limit": 100,
                },
            )

            candles = data.get("candles", [])
            gaps = data.get("gaps", {})
            missing = gaps.get("missingBars", 0)

            if missing:
                await query.edit_message_text(
                    f"⚠️ У даних є пропуски: {missing} свічок.\n"
                    "Сигнал не формую.",
                    reply_markup=main_menu(),
                )
                return

            result = analyze_market(candles)

            if result is None:
                await query.edit_message_text(
                    "⚠️ Недостатньо закритих свічок для аналізу.",
                    reply_markup=main_menu(),
                )
                return

            message = (
                "📊 KOS POCKET AI\n\n"
                f"Актив: {symbol}\n"
                f"Таймфрейм: {timeframe}\n"
                f"Джерело: Pocket Option OTC\n\n"
                f"Сигнал: {result['signal']}\n\n"
                f"Ціна: {result['price']}\n"
                f"EMA 9: {result['ema9']:.6f}\n"
                f"EMA 21: {result['ema21']:.6f}\n"
                f"RSI 14: {result['rsi']:.2f}\n\n"
                f"Причина: {result['reason']}\n"
                f"Закритих свічок: {result['bars']}\n\n"
                "⚠️ Це експериментальний технічний сигнал, "
                "не гарантія результату."
            )

            await query.edit_message_text(
                message,
                reply_markup=main_menu(),
            )

        except Exception as e:
            log.exception("Помилка отримання сигналу")
            await query.edit_message_text(
                f"❌ Помилка котирувань:\n{str(e)[:700]}",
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
        timeframe = list(TIMEFRAMES.keys())[index]
        context.user_data["timeframe"] = timeframe

        await query.edit_message_text(
            f"✅ Таймфрейм: {timeframe}",
            reply_markup=main_menu(),
        )

    elif query.data == "asset":
        await query.edit_message_text("⏳ Завантажую список активів...")

        try:
            symbols = await asyncio.to_thread(load_symbols)
            context.bot_data["symbols"] = symbols

            keyboard = [
                [
                    InlineKeyboardButton(
                        item["name"][:35],
                        callback_data=f"asset_{i}",
                    )
                ]
                for i, item in enumerate(symbols)
            ]
            keyboard.append(
                [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
            )

            await query.edit_message_text(
                "💱 Обери доступний актив:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

        except Exception as e:
            log.exception("Помилка завантаження активів")
            await query.edit_message_text(
                f"❌ Не вдалося завантажити активи:\n{str(e)[:500]}",
                reply_markup=main_menu(),
            )

    elif query.data.startswith("asset_"):
        index = int(query.data.split("_")[1])
        symbols = context.bot_data.get("symbols", [])

        if index < 0 or index >= len(symbols):
            await query.edit_message_text(
                "Список активів застарів. Відкрий вибір активу ще раз.",
                reply_markup=main_menu(),
            )
            return

        item = symbols[index]
        context.user_data["symbol"] = item["symbol"]

        await query.edit_message_text(
            f"✅ Обрано: {item['name']}\n"
            f"Код: {item['symbol']}",
            reply_markup=main_menu(),
        )

    elif query.data == "status":
        await query.edit_message_text(
            "🤖 KOS POCKET AI\n\n"
            "Бот: працює\n"
            f"OTCharts API key: {'налаштований' if API_KEY else 'відсутній'}\n"
            f"Обраний актив: {context.user_data.get('symbol', 'не обраний')}\n"
            f"Таймфрейм: {context.user_data.get('timeframe', '5 секунд')}\n"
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
        "Команди:\n"
        "/start — головне меню\n"
        "/help — допомога"
    )

def main():
    if not TOKEN:
        raise RuntimeError("Не задано TELEGRAM_BOT_TOKEN")

    if not API_KEY:
        raise RuntimeError("Не задано OTCHARTS_API_KEY")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CallbackQueryHandler(buttons))

    log.info("Kos Pocket AI запускається")
    app.run_polling()

if __name__ == "__main__":
    main()

