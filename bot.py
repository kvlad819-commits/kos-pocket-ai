
import os
import json
import logging
import asyncio
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone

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
VENUE = "iq"

TIMEFRAMES = {
    "5 секунд": 5,
    "15 секунд": 15,
    "30 секунд": 30,
    "1 хвилина": 60,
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
        with urllib.request.urlopen(request, timeout=25) as response:
            return json.loads(
                response.read().decode("utf-8")
            )

    except urllib.error.HTTPError as e:
        detail = e.read().decode(
            "utf-8", errors="replace"
        )
        raise RuntimeError(
            f"OTCharts HTTP {e.code}: {detail[:400]}"
        )

    except Exception as e:
        raise RuntimeError(f"Помилка API: {e}")


def load_symbols():
    data = api_get(
        "/v1/symbols",
        {"venue": VENUE}
    )

    symbols = data.get("symbols", [])

    available = [
        item for item in symbols
        if item.get("open") is not False
        and item.get("symbol")
    ]

    # Віддаємо перевагу EUR/USD OTC.
    available.sort(
        key=lambda x: (
            x["symbol"] != "EURUSD-OTC",
            x.get("name", "")
        )
    )

    return available[:5]


def get_candles(symbol, timeframe, limit=100):
    data = api_get(
        "/v1/candles",
        {
            "venue": VENUE,
            "symbol": symbol,
            "tf": timeframe,
            "limit": limit,
        },
    )

    candles = data.get("candles", [])

    if not candles:
        raise RuntimeError("API не повернув свічок")

    gaps = data.get("gaps", {})
    missing = gaps.get("missingBars", 0)

    if missing:
        raise RuntimeError(
            f"У котируваннях пропущено {missing} свічок"
        )

    return candles


def ema(values, period):
    if len(values) < period:
        return None

    result = sum(values[:period]) / period
    multiplier = 2 / (period + 1)

    for value in values[period:]:
        result = (
            value * multiplier
            + result * (1 - multiplier)
        )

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
    if len(candles) < 25:
        return None

    closes = [
        float(c["close"])
        for c in candles
    ]

    fast = ema(closes, 9)
    slow = ema(closes, 21)
    current_rsi = rsi(closes, 14)

    if fast is None or slow is None or current_rsi is None:
        return None

    price = closes[-1]

    if (
        fast > slow
        and price > fast
        and 50 < current_rsi < 68
    ):
        signal = "CALL 🟢"
        reason = "EMA 9 вище EMA 21, RSI підтверджує рух вгору"

    elif (
        fast < slow
        and price < fast
        and 32 < current_rsi < 50
    ):
        signal = "PUT 🔴"
        reason = "EMA 9 нижче EMA 21, RSI підтверджує рух вниз"

    else:
        signal = "WAIT 🟡"
        reason = "Немає достатнього підтвердження напрямку"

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
        [
            InlineKeyboardButton(
                "📡 Перевірити котирування",
                callback_data="check"
            )
        ],
        [
            InlineKeyboardButton(
                "📊 Отримати сигнал",
                callback_data="signal"
            )
        ],
        [
            InlineKeyboardButton(
                "⏱ Таймфрейм",
                callback_data="time"
            )
        ],
        [
            InlineKeyboardButton(
                "💱 Вибрати актив",
                callback_data="asset"
            )
        ],
        [
            InlineKeyboardButton(
                "ℹ️ Статус бота",
                callback_data="status"
            )
        ],
    ]

    return InlineKeyboardMarkup(keyboard)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["timeframe"] = "1 хвилина"

    await update.message.reply_text(
        "🤖 KOS POCKET AI\n\n"
        "Джерело: OTCharts / IQ Option\n"
        "Режим: тестування\n"
        "Автоматичні угоди: вимкнені.\n\n"
        "Обери дію:",
        reply_markup=main_menu(),
    )


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data in ("check", "signal"):
        symbol = context.user_data.get("symbol")

        if not symbol:
            await query.edit_message_text(
                "Спочатку обери актив у меню.",
                reply_markup=main_menu(),
            )
            return

        timeframe = context.user_data.get(
            "timeframe", "1 хвилина"
        )

        await query.edit_message_text(
            "⏳ Перевіряю підключення та отримую свічки..."
        )

        try:
            tf = TIMEFRAMES[timeframe]

            candles = await asyncio.to_thread(
                get_candles,
                symbol,
                tf,
                100 if query.data == "signal" else 5,
            )

            last = candles[-1]
            price = float(last["close"])

            if query.data == "check":
                timestamp = datetime.fromtimestamp(
                    int(last["time"]),
                    tz=timezone.utc
                ).strftime("%d.%m.%Y %H:%M:%S UTC")

                message = (
                    "📡 ПЕРЕВІРКА КОТИРУВАНЬ\n\n"
                    "З'єднання: успішне ✅\n"
                    "Джерело: IQ Option через OTCharts\n"
                    f"Актив: {symbol}\n"
                    f"Таймфрейм: {timeframe}\n"
                    f"Отримано свічок: {len(candles)}\n"
                    f"Остання ціна: {price}\n"
                    f"Час свічки: {timestamp}\n\n"
                    "Котирування надходять."
                )

            else:
                result = analyze_market(candles)

                if result is None:
                    message = (
                        "⚠️ Недостатньо свічок для аналізу."
                    )
                else:
                    message = (
                        "📊 KOS POCKET AI\n\n"
                        f"Актив: {symbol}\n"
                        f"Таймфрейм: {timeframe}\n"
                        "Джерело: IQ Option / OTCharts\n\n"
                        f"Сигнал: {result['signal']}\n\n"
                        f"Ціна: {result['price']}\n"
                        f"EMA 9: {result['ema9']:.6f}\n"
                        f"EMA 21: {result['ema21']:.6f}\n"
                        f"RSI 14: {result['rsi']:.2f}\n\n"
                        f"Причина: {result['reason']}\n"
                        f"Свічок: {result['bars']}\n\n"
                        "⚠️ Експериментальний сигнал. "
                        "Результат не гарантований."
                    )

            await query.edit_message_text(
                message,
                reply_markup=main_menu(),
            )

        except Exception as e:
            log.exception("Помилка котирувань")

            await query.edit_message_text(
                f"❌ Помилка:\n{str(e)[:700]}",
                reply_markup=main_menu(),
            )

    elif query.data == "time":
        keyboard = [
            [
                InlineKeyboardButton(
                    name,
                    callback_data=f"time_{i}"
                )
            ]
            for i, name in enumerate(TIMEFRAMES)
        ]

        keyboard.append([
            InlineKeyboardButton(
                "⬅️ Назад",
                callback_data="back"
            )
        ])

        await query.edit_message_text(
            "⏱ Обери таймфрейм:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    elif query.data.startswith("time_"):
        index = int(query.data.split("_")[1])
        names = list(TIMEFRAMES.keys())

        if index < 0 or index >= len(names):
            return

        timeframe = names[index]
        context.user_data["timeframe"] = timeframe

        await query.edit_message_text(
            f"✅ Таймфрейм: {timeframe}",
            reply_markup=main_menu(),
        )

    elif query.data == "asset":
        await query.edit_message_text(
            "⏳ Завантажую активи IQ Option..."
        )

        try:
            symbols = await asyncio.to_thread(load_symbols)

            if not symbols:
                raise RuntimeError(
                    "Немає доступних активів для цього ключа"
                )

            context.bot_data["symbols"] = symbols

            keyboard = [
                [
                    InlineKeyboardButton(
                        item["name"][:35],
                        callback_data=f"asset_{i}"
                    )
                ]
                for i, item in enumerate(symbols)
            ]

            keyboard.append([
                InlineKeyboardButton(
                    "⬅️ Назад",
                    callback_data="back"
                )
            ])

            await query.edit_message_text(
                "💱 Обери актив:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

        except Exception as e:
            log.exception("Помилка активів")

            await query.edit_message_text(
                f"❌ Не вдалося завантажити активи:\n{str(e)[:500]}",
                reply_markup=main_menu(),
            )

    elif query.data.startswith("asset_"):
        index = int(query.data.split("_")[1])
        symbols = context.bot_data.get("symbols", [])

        if index < 0 or index >= len(symbols):
            await query.edit_message_text(
                "Список активів застарів. Завантаж його ще раз.",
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
            f"API key: {'налаштований' if API_KEY else 'відсутній'}\n"
            f"Актив: {context.user_data.get('symbol', 'не обраний')}\n"
            f"Таймфрейм: {context.user_data.get('timeframe', '1 хвилина')}\n"
            "Джерело: IQ Option / OTCharts\n"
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

