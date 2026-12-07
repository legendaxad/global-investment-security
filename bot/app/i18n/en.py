"""English messages (the reference: every key must exist here). Values are HTML; placeholders
are filled with already-escaped values by app.formatting."""

MESSAGES: dict[str, str] = {
    "lang_name": "English",
    "welcome": (
        "👋 <b>Welcome to Global Investment &amp; Security!</b>\n\n"
        "I show delayed US stock prices, your watchlist and your price alerts. "
        "Watch and analyse only: no trading.\n\n"
        "<b>Link your account</b>\n"
        "1. Log in on the website and open Settings → Telegram.\n"
        "2. Tap “Link Telegram” and open the link, or send me <code>/link CODE</code>.\n\n"
        "Send /help to see all commands."
    ),
    "help": (
        "<b>Commands</b>\n"
        "/price AAPL – price and today's change\n"
        "/market – US market overview (SPY, QQQ, DIA)\n"
        "/watchlist – your watchlist\n"
        "/add MSFT – add to your watchlist\n"
        "/remove MSFT – remove from your watchlist\n"
        "/alert AAPL &gt; 200 – price alert (also &lt; 180, +5%, -5%)\n"
        "/alerts – your active alerts\n"
        "/lang en|uz|ko|ru – language\n"
        "/unlink – unlink this Telegram account\n"
        "/link CODE – link your account"
    ),
    "linked": "✅ Linked! Hello, <b>{name}</b>.\nTry /price AAPL or /help.",
    "link_usage": "Send the 8-character code from the website, for example:\n<code>/link ABCD2345</code>",
    "symbol_usage": "Send a symbol, for example: <code>/{command} AAPL</code>",
    "alert_usage": (
        "I couldn't read that alert. Examples:\n"
        "<code>/alert AAPL &gt; 200</code> – price rises to $200\n"
        "<code>/alert AAPL &lt; 180</code> – price falls to $180\n"
        "<code>/alert AAPL +5%</code> – up 5% today\n"
        "<code>/alert AAPL -5%</code> – down 5% today"
    ),
    "lang_usage": "Choose a language: <code>/lang en</code>, <code>/lang uz</code>, <code>/lang ko</code> or <code>/lang ru</code>",
    "unknown": "I don't know that command. Send /help to see what I can do.",
    # price and market
    "delayed": "Delayed",
    "as_of": "as of {time}",
    "day_range": "Day range",
    "prev_close": "Prev. close",
    "stale_note": "⚠️ Live data unavailable; showing the last known price.",
    "no_price": "no price",
    "disclaimer": "Delayed data. Educational information, not financial advice.",
    "market_title": "📊 <b>US market</b> (index ETFs)",
    # watchlist
    "watchlist_title": "⭐ <b>{name}</b> ({count})",
    "watchlist_empty": "Your watchlist is empty. Add a stock: <code>/add AAPL</code>",
    "btn_price": "📈 {symbol}",
    "btn_remove": "✖ Remove",
    "added": "✅ <b>{symbol}</b> ({name}) added to your watchlist.",
    "removed": "🗑 <b>{symbol}</b> removed from your watchlist.",
    # alerts
    "cond_price_above": "{symbol} at or above {value}",
    "cond_price_below": "{symbol} at or below {value}",
    "cond_pct_change_up": "{symbol} up {value} or more today",
    "cond_pct_change_down": "{symbol} down {value} or more today",
    "alert_created": "🔔 Alert set: <b>{condition}</b>\nCurrent price: {price}\nI'll message you here when it triggers.",
    "alerts_title": "🔔 <b>Your active alerts</b> ({count})",
    "alerts_empty": "You have no active alerts. Create one: <code>/alert AAPL &gt; 200</code>",
    "alert_line": "{n}. {condition} · now {price}",
    "btn_pause": "⏸ Pause {n}",
    "btn_delete": "🗑 Delete {n}",
    "alert_paused": "⏸ Alert paused.",
    "alert_deleted": "🗑 Alert deleted.",
    # settings
    "lang_set": "✅ Language: English",
    "unlink_confirm": "Unlink this Telegram account? You will stop getting alerts here.",
    "btn_unlink_yes": "Yes, unlink",
    "btn_cancel": "Cancel",
    "unlinked": "Done: this Telegram account is unlinked. Link again any time with a new code.",
    "cancelled": "Cancelled.",
    # errors
    "err_not_linked": (
        "Your Telegram account isn't linked yet. Get a code on the website (Settings → Telegram), "
        "then send <code>/link CODE</code>."
    ),
    "err_rate_limited": "Too many requests, try again in a minute.",
    "err_unavailable": "Service temporarily unavailable. Please try again later.",
    "err_generic": "Something went wrong. Please try again.",
    "err_not_found": "Not found.",
    "err_invalid": "That input isn't valid.",
    "err_invalid_code": "That code is invalid or has expired. Get a new one on the website.",
    "err_already_linked": "This Telegram account is already linked to another user. Unlink it there first.",
    "err_symbol_not_found": "Symbol not found. I support stocks and ETFs listed on NASDAQ and NYSE.",
    "err_already_in_watchlist": "That stock is already in your watchlist.",
    "err_watchlist_full": "Your watchlist is full. Remove a stock first.",
    "err_not_in_watchlist": "That stock isn't in your watchlist.",
    "err_alert_limit": "You've reached the maximum number of active alerts. Pause or delete one first.",
    "err_alert_not_found": "That alert no longer exists.",
    "err_invalid_threshold": "That value is out of range. Prices: $0.01 to $1,000,000. Percentages: 0.1% to 50%.",
    # command menu (Telegram's "/" list)
    "cmd_price": "Price and today's change",
    "cmd_market": "US market overview",
    "cmd_watchlist": "Your watchlist",
    "cmd_add": "Add a stock to your watchlist",
    "cmd_remove": "Remove a stock from your watchlist",
    "cmd_alert": "Create a price alert",
    "cmd_alerts": "Your active alerts",
    "cmd_lang": "Change language",
    "cmd_help": "All commands",
    "cmd_unlink": "Unlink this Telegram account",
}
