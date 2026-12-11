"""Russian messages. Missing keys fall back to English."""

MESSAGES: dict[str, str] = {
    "lang_name": "Русский",
    "welcome": (
        "👋 <b>Добро пожаловать в Global Investment &amp; Security!</b>\n\n"
        "Я показываю цены акций США с задержкой, ваш список наблюдения и ценовые оповещения. "
        "Никакой реальной торговли: только симулятор на виртуальные деньги. Без депозитов, призов и реальных денег.\n\n"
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
        "/paper – виртуальный портфель (симуляция)\n"
        "/buy AAPL 10 | /sell AAPL 5 – виртуальная заявка\n"
        "/orders – ваши виртуальные заявки · /cancel ID\n"
        "/reset – начать симуляцию заново\n"
        "/forgot – ссылка для сброса пароля\n"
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
    # --- paper trading (virtual money only) and /forgot, v1.2.0 ---
    'paper_banner': '🧪 <b>Симуляция · виртуальные деньги</b>',
    'paper_summary': 'Стоимость <b>{equity}</b> · результат {pnl} ({pct})\nДеньги {cash} · доступно {available}',
    'paper_positions': '<b>Позиции</b>',
    'paper_position': '<b>{symbol}</b> {qty} @ {avg} · сейчас {price} · {pnl} ({pct})',
    'paper_no_positions': 'Позиций пока нет. Попробуйте <code>/buy AAPL 10</code>.',
    'paper_pending_count': '⏳ Ожидающих заявок: {count}: /orders',
    'paper_market_open': '🟢 Рынок США открыт, закрытие {time}',
    'paper_market_closed': '🔴 Рынок США закрыт, открытие {time}',
    'paper_help_short': '/buy AAPL 10 · /sell AAPL 5 · /orders · /reset',
    'paper_confirm_buy': 'Купить <b>{qty} {symbol}</b> ({name})?',
    'paper_confirm_sell': 'Продать <b>{qty} {symbol}</b> ({name})?',
    'paper_est_quote': 'Котировка {quote} · ожидаемая цена {price} (с проскальзыванием)',
    'paper_est_total': 'Сумма {amount} · комиссия {fee} · <b>итого {total}</b>',
    'paper_est_reserve': 'Резерв на время ожидания: {reserve}',
    'paper_fill_rule': 'Исполнится по первой свежей цене после {time} (только в часы торгов). Виртуальные деньги: ничего реально не покупается и не продаётся.',
    'paper_side_buy': 'ПОКУПКА',
    'paper_side_sell': 'ПРОДАЖА',
    'paper_status_pending': 'ожидает',
    'paper_status_filled': 'исполнена',
    'paper_status_rejected': 'отклонена',
    'paper_status_cancelled': 'отменена',
    'paper_status_expired': 'истекла',
    'paper_fills_after': 'после {time}',
    'paper_no_orders': 'Заявок пока нет.',
    'paper_orders_title': '<b>Ваши последние заявки</b>',
    'paper_cancel_hint': 'Отменить ожидающую заявку: <code>/cancel ID</code>',
    'paper_buy_usage': 'Пример: <code>/buy AAPL 10</code> (целые акции, акции США). Только виртуальные деньги.',
    'paper_sell_usage': 'Пример: <code>/sell AAPL 5</code> (целые акции, которые у вас есть). Только виртуальные деньги.',
    'paper_cancel_usage': 'Пример: <code>/cancel ID</code> (номер из /orders)',
    'paper_cancelled': '🗑 Отменено: {order}',
    'paper_reset_confirm': '🧪 Начать симуляцию заново с новыми виртуальными деньгами? Текущий портфель уйдёт в архив, ожидающие заявки будут отменены. Осталось сбросов за 30 дней: {left}.',
    'paper_dismissed': 'Отменено. Ничего не изменилось.',
    'paper_reset_done': '🧪 Готово: новый виртуальный портфель. Отправьте /paper.',
    'paper_placed': '⏳ Заявка принята (симуляция): {order}\nНапишу, когда она исполнится.',
    'paper_ok': 'Готово',
    'btn_paper_confirm': '✅ Подтвердить (симуляция)',
    'forgot_link': '🔑 <b>Сброс пароля</b>\nОткройте ссылку в течение {minutes} минут, чтобы задать новый пароль (работает один раз):\n{link}\n\n<i>Никому не передавайте ссылку. Если вы не запрашивали её, просто проигнорируйте сообщение.</i>',
    'cmd_paper': 'Виртуальный портфель (симуляция)',
    'cmd_forgot': 'Ссылка для сброса пароля',
    'err_paper_disabled': 'Учебная торговля пока недоступна.',
    'err_paper_us_only': 'Учебная торговля доступна только для акций США (NYSE, NASDAQ).',
    'err_paper_bad_qty': 'Только целые акции, от 1 до 1 000 000.',
    'err_paper_no_quote': 'Цена сейчас недоступна. Попробуйте через минуту.',
    'err_paper_daily_limit': 'Достигнут дневной лимит заявок. Попробуйте завтра.',
    'err_paper_pending_limit': 'Слишком много ожидающих заявок. Дождитесь исполнения или отмените одну (/cancel).',
    'err_paper_position_limit': 'Слишком много разных акций. Сначала продайте одну.',
    'err_paper_insufficient_cash': 'Недостаточно виртуальных денег для этой заявки.',
    'err_paper_insufficient_shares': 'Недостаточно акций для продажи (ожидающие продажи тоже учитываются).',
    'err_paper_order_not_found': 'Такой заявки нет. Смотрите /orders.',
    'err_paper_order_not_pending': 'Эта заявка уже не ожидает исполнения.',
    'err_paper_reset_limit': 'Вы использовали все сбросы за последние 30 дней.',
    'err_paper_conflict': 'Портфель изменился. Попробуйте ещё раз.',
    'err_confirm_expired': 'Срок действия кнопки истёк. Начните заново.',
    'err_cannot_reset_superadmin': 'Не для аккаунта суперадмина: используйте серверный CLI.',
}
