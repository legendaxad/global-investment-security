"""English messages (the reference: every key must exist here). Values are HTML; placeholders
are filled with already-escaped values by app.formatting."""

MESSAGES: dict[str, str] = {
    "lang_name": "English",
    "welcome": (
        "👋 <b>Welcome to Global Investment &amp; Security!</b>\n\n"
        "I show delayed US stock prices, your watchlist and your price alerts. "
        "No real trading: a virtual-money simulator only. No deposits, no prizes, no real money, ever.\n\n"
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
        "/paper – virtual portfolio (simulation)\n"
        "/buy AAPL 10 | /sell AAPL 5 – virtual order\n"
        "/orders – your virtual orders · /cancel ID\n"
        "/reset – start the simulation again\n"
        "/forgot – password reset link\n"
        "/lang en|uz|ko|ru – language\n"

        "/notify_off | /notify_on – announcements off / on\n"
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

    # --- superadmin (only the superadmin's account ever sees these) ---
    "adm_ask_totp": "🔐 Send your current 6-digit 2FA code. I delete your message right away.",
    "adm_ask_password": "🔐 Send the admin password. I delete your message right away.",
    "adm_unlocked": "🔓 Admin unlocked for {minutes} min.\n\n{commands}",
    "adm_already": "🔓 Admin is unlocked ({minutes} min left).\n\n{commands}",
    "adm_commands": (
        "/status – status summary\n/invite [days] [note] – new invite link\n/invites – unused invites\n"
        "/revoke ID – revoke an invite\n/requests – pending access requests\n/lock – lock now\n/stats – numbers for today\n/users – all users\n/user EMAIL – one user, with actions\n/audit – latest audit events\n/broadcast TEXT – announcement to users"
    ),
    "adm_wrong": "❌ Wrong code. Send it again, or /admin to start over.",
    "adm_lockout": "⛔ Admin is locked for {minutes} min after too many wrong codes.",
    "adm_locked": "🔒 Locked. Send /admin to unlock.",
    "adm_need_2fa": "Turn on 2FA on the website first (Settings → Two-factor authentication).",
    "adm_need_password": "No admin password yet: set it on the server with scripts/admin.sh set-password.",
    "adm_lock_done": "🔒 Admin locked.",
    "adm_invite_usage": "Usage: <code>/invite [days 1-90] [note]</code>, e.g. <code>/invite 7 for Dana</code>",
    "adm_invite_created": "🎟 Invite (single use, {expiry}):\n{link}\n\nForward this message to the person.",
    "adm_expires_days": "valid {days} days",
    "adm_no_expiry": "no expiry",
    "adm_invites_none": "No unused invites.",
    "adm_invites_title": "<b>Unused invites</b> (revoke: /revoke ID)",
    "adm_revoke_usage": "Usage: <code>/revoke ID</code> (the first 8 characters from /invites)",
    "adm_revoked": "Invite {id} revoked.",
    "adm_invite_gone": "No unused invite with that ID.",
    "adm_requests_none": "No pending access requests.",
    "adm_request": "📩 <b>{name}</b> ({email}){tg}{account}\n{reason}",
    "adm_has_account": "\n⚠️ this email already has an account",
    "adm_approved": "✅ Approved: {name}",
    "adm_approved_link": "🎟 Invite for {name} (single use, 14 days):\n{link}\n\nForward this message to them.",
    "adm_rejected": "❌ Rejected: {name}",
    "adm_request_done": "Already decided.",
    "btn_approve": "Approve",
    "btn_reject": "Reject",
    # --- v1.1.1 ---
    "notify_off_done": "🔕 Announcements are off. Price alerts still arrive. Turn them back on: /notify_on",
    "notify_on_done": "🔔 Announcements are on. Turn them off: /notify_off",
    "adm_users_title": "<b>Users</b> ({total}) · page {page}/{pages}",
    "adm_last_login": "last login",
    "adm_user_usage": "Usage: <code>/user email@example.com</code>",
    "adm_user": "👤 <b>{email}</b>\n{name} · {status} · {role}\ncreated {created}\nlast login {last_login}\n2FA {two_fa} · Telegram {telegram} · announcements {announcements} · {language}\nsessions {sessions} · alerts {alerts} · watchlists {watchlists}",
    "adm_active": "active",
    "adm_disabled": "disabled",
    "adm_yes": "yes",
    "adm_no": "no",
    "adm_user_not_found": "No account with that email.",
    "adm_not_self": "Not for the superadmin's own account (use the server CLI).",
    "adm_confirm_expired": "This button has expired. Start again.",
    "adm_confirm_disable": "Disable <b>{email}</b>? They are logged out everywhere and can't log in. (Valid {minutes} min.)",
    "adm_confirm_enable": "Enable <b>{email}</b> again? (Valid {minutes} min.)",
    "adm_confirm_revoke": "Log <b>{email}</b> out of every session? (Valid {minutes} min.)",
    "adm_confirm_reset": "Make a one-time password reset link for <b>{email}</b>? Older links stop working. (Valid {minutes} min.)",
    "adm_done_disable": "⛔ Disabled: {email}",
    "adm_done_enable": "✅ Enabled: {email}",
    "adm_done_revoke": "🚪 {email}: {count} session(s) ended.",
    "adm_done_reset": "🔑 Reset link for {email} (single use, until {expires}):\n{link}\n\nSend it to them yourself. Anyone with the link can set the password.",
    "adm_audit_title": "<b>Audit log</b> (latest 15)",
    "adm_audit_none": "No audit events yet.",
    "adm_broadcast_usage": "Usage: <code>/broadcast your text</code>\nSent to linked users who haven't turned announcements off. You get a preview first.",
    "adm_broadcast_preview": "📢 <b>Preview</b>, to {count} people (valid {minutes} min):\n\n{text}",
    "adm_broadcast_queued": "📢 Queued for {count} people. They're sent over the next minutes.",
    "adm_broadcast_limit": "Too many announcements today. Try again tomorrow.",
    "adm_broadcast_too_long": "That's too long (at most 1000 characters).",
    "btn_disable": "⛔ Disable",
    "btn_enable": "✅ Enable",
    "btn_revoke_sessions": "🚪 Revoke sessions",
    "btn_reset_link": "🔑 Reset link",
    "btn_confirm": "✅ Confirm",
    # --- paper trading (virtual money only) and /forgot, v1.2.0 ---
    'paper_banner': '🧪 <b>Simulation · virtual money</b>',
    'paper_summary': 'Equity <b>{equity}</b> · P&amp;L {pnl} ({pct})\nCash {cash} · available {available}',
    'paper_positions': '<b>Positions</b>',
    'paper_position': '<b>{symbol}</b> {qty} @ {avg} · now {price} · {pnl} ({pct})',
    'paper_no_positions': 'No positions yet. Try <code>/buy AAPL 10</code>.',
    'paper_pending_count': '⏳ {count} pending order(s): /orders',
    'paper_market_open': '🟢 US market open, closes {time}',
    'paper_market_closed': '🔴 US market closed, opens {time}',
    'paper_help_short': '/buy AAPL 10 · /sell AAPL 5 · /orders · /reset',
    'paper_confirm_buy': 'Buy <b>{qty} {symbol}</b> ({name})?',
    'paper_confirm_sell': 'Sell <b>{qty} {symbol}</b> ({name})?',
    'paper_est_quote': 'Quote {quote} · est. price {price} (incl. slippage)',
    'paper_est_total': 'Amount {amount} · fee {fee} · <b>total {total}</b>',
    'paper_est_reserve': 'Held while pending: {reserve}',
    'paper_fill_rule': 'Fills at the first fresh price after {time} (market hours only). Virtual money: nothing real is bought or sold.',
    'paper_side_buy': 'BUY',
    'paper_side_sell': 'SELL',
    'paper_status_pending': 'pending',
    'paper_status_filled': 'filled',
    'paper_status_rejected': 'rejected',
    'paper_status_cancelled': 'cancelled',
    'paper_status_expired': 'expired',
    'paper_fills_after': 'after {time}',
    'paper_no_orders': 'No orders yet.',
    'paper_orders_title': '<b>Your latest orders</b>',
    'paper_cancel_hint': 'Cancel a pending order: <code>/cancel ID</code>',
    'paper_buy_usage': 'Usage: <code>/buy AAPL 10</code> (whole shares, US stocks). Virtual money only.',
    'paper_sell_usage': 'Usage: <code>/sell AAPL 5</code> (whole shares you hold). Virtual money only.',
    'paper_cancel_usage': 'Usage: <code>/cancel ID</code> (the number from /orders)',
    'paper_cancelled': '🗑 Cancelled: {order}',
    'paper_reset_confirm': '🧪 Start the simulation again with fresh virtual cash? Your current portfolio is archived and pending orders are cancelled. Resets left in 30 days: {left}.',
    'paper_dismissed': 'Cancelled. Nothing changed.',
    'paper_reset_done': '🧪 Done: a fresh virtual portfolio. Send /paper.',
    'paper_placed': "⏳ Order placed (simulation): {order}\nI'll message you when it fills.",
    'paper_ok': 'Done',
    'btn_paper_confirm': '✅ Confirm (simulation)',
    'forgot_link': "🔑 <b>Password reset</b>\nOpen this link within {minutes} minutes to set a new password (it works once):\n{link}\n\n<i>Never share this link. If you didn't ask for it, ignore this message.</i>",
    'cmd_paper': 'Virtual portfolio (simulation)',
    'cmd_forgot': 'Password reset link',
    'err_paper_disabled': "Paper trading isn't available yet.",
    'err_paper_us_only': 'Paper trading supports US-listed stocks (NYSE, NASDAQ) only.',
    'err_paper_bad_qty': 'Whole shares only, from 1 to 1,000,000.',
    'err_paper_no_quote': 'No price available right now. Try again in a minute.',
    'err_paper_daily_limit': "You've reached today's order limit. Try again tomorrow.",
    'err_paper_pending_limit': 'Too many pending orders. Wait for fills or /cancel one.',
    'err_paper_position_limit': 'Too many different stocks. Sell one first.',
    'err_paper_insufficient_cash': 'Not enough virtual cash for this order.',
    'err_paper_insufficient_shares': "You don't hold enough shares to sell (pending sells count too).",
    'err_paper_order_not_found': 'No such order. See /orders.',
    'err_paper_order_not_pending': 'That order is no longer pending.',
    'err_paper_reset_limit': "You've used all resets for the last 30 days.",
    'err_paper_conflict': 'Your portfolio changed. Please try again.',
    'err_confirm_expired': 'This button has expired. Start again.',
    'err_cannot_reset_superadmin': 'Not for the superadmin account: use the server CLI.',
}
