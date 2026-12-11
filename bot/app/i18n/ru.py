"""Russian messages. Missing keys fall back to English."""

MESSAGES: dict[str, str] = {
    "lang_name": "Русский",
    "welcome": (
        "👋 <b>Добро пожаловать в Global Investment &amp; Security!</b>\n\n"
        "Я показываю цены акций США с задержкой, ваш список наблюдения и ценовые оповещения. "
        "Только наблюдение и анализ: без торговли.\n\n"
        "<b>Привяжите аккаунт</b>\n"
        "1. Войдите на сайт и откройте Настройки → Telegram.\n"
        "2. Нажмите «Привязать Telegram» и откройте ссылку или отправьте мне <code>/link КОД</code>.\n\n"
        "Все команды: /help"
    ),
    "help": (
        "<b>Команды</b>\n"
        "/price AAPL – цена и изменение за день\n"
        "/market – обзор рынка США (SPY, QQQ, DIA)\n"
        "/watchlist – ваш список наблюдения\n"
        "/add MSFT – добавить в список\n"
        "/remove MSFT – удалить из списка\n"
        "/alert AAPL &gt; 200 – ценовое оповещение (также &lt; 180, +5%, -5%)\n"
        "/alerts – активные оповещения\n"
        "/lang en|uz|ko|ru – язык\n"

        "/notify_off | /notify_on – отключить / включить объявления\n"
        "/unlink – отвязать этот Telegram-аккаунт\n"
        "/link КОД – привязать аккаунт"
    ),
    "linked": "✅ Готово! Здравствуйте, <b>{name}</b>.\nПопробуйте /price AAPL или /help.",
    "link_usage": "Отправьте 8-символьный код с сайта, например:\n<code>/link ABCD2345</code>",
    "symbol_usage": "Укажите тикер, например: <code>/{command} AAPL</code>",
    "alert_usage": (
        "Не удалось разобрать оповещение. Примеры:\n"
        "<code>/alert AAPL &gt; 200</code> – цена поднимется до $200\n"
        "<code>/alert AAPL &lt; 180</code> – цена опустится до $180\n"
        "<code>/alert AAPL +5%</code> – рост на 5% за день\n"
        "<code>/alert AAPL -5%</code> – падение на 5% за день"
    ),
    "lang_usage": "Выберите язык: <code>/lang en</code>, <code>/lang uz</code>, <code>/lang ko</code> или <code>/lang ru</code>",
    "unknown": "Я не знаю такой команды. Отправьте /help, чтобы увидеть список.",
    "delayed": "С задержкой",
    "as_of": "на {time}",
    "day_range": "Диапазон дня",
    "prev_close": "Пред. закрытие",
    "stale_note": "⚠️ Актуальные данные недоступны; показана последняя известная цена.",
    "no_price": "нет цены",
    "disclaimer": "Данные с задержкой. Образовательная информация, не финансовый совет.",
    "market_title": "📊 <b>Рынок США</b> (индексные ETF)",
    "watchlist_title": "⭐ <b>{name}</b> ({count})",
    "watchlist_empty": "Ваш список пуст. Добавьте акцию: <code>/add AAPL</code>",
    "btn_price": "📈 {symbol}",
    "btn_remove": "✖ Удалить",
    "added": "✅ <b>{symbol}</b> ({name}) добавлен в список наблюдения.",
    "removed": "🗑 <b>{symbol}</b> удалён из списка наблюдения.",
    "cond_price_above": "{symbol} на уровне {value} или выше",
    "cond_price_below": "{symbol} на уровне {value} или ниже",
    "cond_pct_change_up": "{symbol} вырос на {value} или больше за день",
    "cond_pct_change_down": "{symbol} упал на {value} или больше за день",
    "alert_created": "🔔 Оповещение создано: <b>{condition}</b>\nТекущая цена: {price}\nЯ напишу сюда, когда условие сработает.",
    "alerts_title": "🔔 <b>Активные оповещения</b> ({count})",
    "alerts_empty": "У вас нет активных оповещений. Создайте: <code>/alert AAPL &gt; 200</code>",
    "alert_line": "{n}. {condition} · сейчас {price}",
    "btn_pause": "⏸ Пауза {n}",
    "btn_delete": "🗑 Удалить {n}",
    "alert_paused": "⏸ Оповещение приостановлено.",
    "alert_deleted": "🗑 Оповещение удалено.",
    "lang_set": "✅ Язык: русский",
    "unlink_confirm": "Отвязать этот Telegram-аккаунт? Оповещения сюда больше не будут приходить.",
    "btn_unlink_yes": "Да, отвязать",
    "btn_cancel": "Отмена",
    "unlinked": "Готово: Telegram-аккаунт отвязан. Привязать снова можно в любой момент с новым кодом.",
    "cancelled": "Отменено.",
    "err_not_linked": (
        "Ваш Telegram-аккаунт ещё не привязан. Получите код на сайте (Настройки → Telegram) "
        "и отправьте <code>/link КОД</code>."
    ),
    "err_rate_limited": "Слишком много запросов, попробуйте через минуту.",
    "err_unavailable": "Сервис временно недоступен. Попробуйте позже.",
    "err_generic": "Что-то пошло не так. Попробуйте ещё раз.",
    "err_not_found": "Не найдено.",
    "err_invalid": "Некорректный ввод.",
    "err_invalid_code": "Код неверный или устарел. Получите новый на сайте.",
    "err_already_linked": "Этот Telegram-аккаунт уже привязан к другому пользователю. Сначала отвяжите его там.",
    "err_symbol_not_found": "Тикер не найден. Поддерживаются акции и ETF с бирж NASDAQ и NYSE.",
    "err_already_in_watchlist": "Эта акция уже есть в вашем списке.",
    "err_watchlist_full": "Ваш список заполнен. Сначала удалите какую-нибудь акцию.",
    "err_not_in_watchlist": "Этой акции нет в вашем списке.",
    "err_alert_limit": "Достигнут лимит активных оповещений. Сначала приостановите или удалите одно.",
    "err_alert_not_found": "Этого оповещения больше нет.",
    "err_invalid_threshold": "Значение вне допустимого диапазона. Цена: от $0.01 до $1,000,000. Проценты: от 0.1% до 50%.",
    "cmd_price": "Цена и изменение за день",
    "cmd_market": "Обзор рынка США",
    "cmd_watchlist": "Список наблюдения",
    "cmd_add": "Добавить акцию в список",
    "cmd_remove": "Удалить акцию из списка",
    "cmd_alert": "Создать ценовое оповещение",
    "cmd_alerts": "Активные оповещения",
    "cmd_lang": "Сменить язык",
    "cmd_help": "Все команды",
    "cmd_unlink": "Отвязать Telegram-аккаунт",
    # --- v1.1.1 ---
    "notify_off_done": "🔕 Объявления отключены. Ценовые оповещения по-прежнему приходят. Включить снова: /notify_on",
    "notify_on_done": "🔔 Объявления включены. Отключить: /notify_off",
}
