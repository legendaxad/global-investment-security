"""Uzbek (Latin script) messages. Must have every key in en.py."""

MESSAGES: dict[str, str] = {
    "lang_name": "O‘zbekcha",
    "welcome": (
        "👋 <b>Global Investment &amp; Security’ga xush kelibsiz!</b>\n\n"
        "Men AQSh aksiyalarining kechiktirilgan narxlarini, kuzatuv ro‘yxatingizni va narx "
        "ogohlantirishlaringizni ko‘rsataman. Haqiqiy savdo yo‘q: faqat virtual pul bilan simulyator. "
        "Depozit yo‘q, sovrin yo‘q, hech qachon haqiqiy pul yo‘q.\n\n"
        "<b>Hisobingizni ulang</b>\n"
        "1. Saytga kiring va Sozlamalar → Telegram bo‘limini oching.\n"
        "2. “Telegramni ulash” tugmasini bosib havolani oching yoki menga <code>/link KOD</code> yuboring.\n\n"
        "Barcha buyruqlar uchun /help yuboring."
    ),
    "help": (
        "<b>Buyruqlar</b>\n"
        "/price AAPL – narx va bugungi o‘zgarish\n"
        "/market – AQSh bozori sharhi (SPY, QQQ, DIA)\n"
        "/watchlist – kuzatuv ro‘yxatingiz\n"
        "/add MSFT – ro‘yxatga qo‘shish\n"
        "/remove MSFT – ro‘yxatdan olib tashlash\n"
        "/alert AAPL &gt; 200 – narx ogohlantirishi (shuningdek &lt; 180, +5%, -5%)\n"
        "/alerts – faol ogohlantirishlar\n"
        "/paper – virtual portfel (simulyatsiya)\n"
        "/buy AAPL 10 | /sell AAPL 5 – virtual buyruq\n"
        "/orders – virtual buyruqlaringiz · /cancel ID\n"
        "/reset – simulyatsiyani qaytadan boshlash\n"
        "/forgot – parolni tiklash havolasi\n"
        "/lang en|uz|ko|ru – til\n"

        "/notify_off | /notify_on – e’lonlarni o‘chirish / yoqish\n"
        "/unlink – ushbu Telegram hisobini uzish\n"
        "/link KOD – hisobingizni ulash"
    ),
    "linked": "✅ Ulandi! Salom, <b>{name}</b>.\n/price AAPL yoki /help buyrug‘ini sinab ko‘ring.",
    "link_usage": "Saytdagi 8 belgili kodni yuboring, masalan:\n<code>/link ABCD2345</code>",
    "symbol_usage": "Tikerni yuboring, masalan: <code>/{command} AAPL</code>",
    "alert_usage": (
        "Ogohlantirishni tushunmadim. Misollar:\n"
        "<code>/alert AAPL &gt; 200</code> – narx $200 gacha ko‘tarilsa\n"
        "<code>/alert AAPL &lt; 180</code> – narx $180 gacha tushsa\n"
        "<code>/alert AAPL +5%</code> – bugun 5% o‘ssa\n"
        "<code>/alert AAPL -5%</code> – bugun 5% tushsa"
    ),
    "lang_usage": "Tilni tanlang: <code>/lang en</code>, <code>/lang uz</code>, <code>/lang ko</code> yoki <code>/lang ru</code>",
    "unknown": "Bu buyruqni bilmayman. Imkoniyatlarimni ko‘rish uchun /help yuboring.",
    "delayed": "Kechiktirilgan",
    "as_of": "{time} holatiga",
    "day_range": "Kunlik oraliq",
    "prev_close": "Oldingi yopilish",
    "stale_note": "⚠️ Jonli ma’lumot mavjud emas; oxirgi ma’lum narx ko‘rsatilmoqda.",
    "no_price": "narx yo‘q",
    "disclaimer": "Kechiktirilgan ma’lumot. Ta’limiy ma’lumot, moliyaviy maslahat emas.",
    "market_title": "📊 <b>AQSh bozori</b> (indeks ETF’lari)",
    "watchlist_title": "⭐ <b>{name}</b> ({count})",
    "watchlist_empty": "Kuzatuv ro‘yxatingiz bo‘sh. Aksiya qo‘shing: <code>/add AAPL</code>",
    "btn_price": "📈 {symbol}",
    "btn_remove": "✖ O‘chirish",
    "added": "✅ <b>{symbol}</b> ({name}) kuzatuv ro‘yxatiga qo‘shildi.",
    "removed": "🗑 <b>{symbol}</b> kuzatuv ro‘yxatidan olib tashlandi.",
    "cond_price_above": "{symbol} {value} yoki undan yuqori",
    "cond_price_below": "{symbol} {value} yoki undan past",
    "cond_pct_change_up": "{symbol} bugun {value} yoki ko‘proq o‘ssa",
    "cond_pct_change_down": "{symbol} bugun {value} yoki ko‘proq tushsa",
    "alert_created": (
        "🔔 Ogohlantirish o‘rnatildi: <b>{condition}</b>\nJoriy narx: {price}\n"
        "Shart bajarilganda shu yerga xabar yuboraman."
    ),
    "alerts_title": "🔔 <b>Faol ogohlantirishlaringiz</b> ({count})",
    "alerts_empty": "Faol ogohlantirishlaringiz yo‘q. Yangisini yarating: <code>/alert AAPL &gt; 200</code>",
    "alert_line": "{n}. {condition} · hozir {price}",
    "btn_pause": "⏸ To‘xtatish {n}",
    "btn_delete": "🗑 O‘chirish {n}",
    "alert_paused": "⏸ Ogohlantirish to‘xtatildi.",
    "alert_deleted": "🗑 Ogohlantirish o‘chirildi.",
    "lang_set": "✅ Til: O‘zbekcha",
    "unlink_confirm": "Ushbu Telegram hisobini uzasizmi? Bu yerga ogohlantirishlar kelmay qoladi.",
    "btn_unlink_yes": "Ha, uzish",
    "btn_cancel": "Bekor qilish",
    "unlinked": "Tayyor: bu Telegram hisobi uzildi. Istalgan vaqtda yangi kod bilan qayta ulashingiz mumkin.",
    "cancelled": "Bekor qilindi.",
    "err_not_linked": (
        "Telegram hisobingiz hali ulanmagan. Saytda kod oling (Sozlamalar → Telegram), "
        "so‘ng <code>/link KOD</code> yuboring."
    ),
    "err_rate_limited": "So‘rovlar juda ko‘p, bir daqiqadan so‘ng qayta urinib ko‘ring.",
    "err_unavailable": "Xizmat vaqtincha ishlamayapti. Keyinroq qayta urinib ko‘ring.",
    "err_generic": "Xatolik yuz berdi. Qayta urinib ko‘ring.",
    "err_not_found": "Topilmadi.",
    "err_invalid": "Kiritilgan ma’lumot noto‘g‘ri.",
    "err_invalid_code": "Bu kod noto‘g‘ri yoki muddati o‘tgan. Saytdan yangisini oling.",
    "err_already_linked": "Bu Telegram hisobi boshqa foydalanuvchiga ulangan. Avval u yerda uzing.",
    "err_symbol_not_found": "Tiker topilmadi. NASDAQ va NYSE’dagi aksiyalar va ETF’lar qo‘llab-quvvatlanadi.",
    "err_already_in_watchlist": "Bu aksiya allaqachon ro‘yxatingizda bor.",
    "err_watchlist_full": "Kuzatuv ro‘yxatingiz to‘lgan. Avval birorta aksiyani olib tashlang.",
    "err_not_in_watchlist": "Bu aksiya ro‘yxatingizda yo‘q.",
    "err_alert_limit": "Faol ogohlantirishlar chegarasiga yetdingiz. Avval birini to‘xtating yoki o‘chiring.",
    "err_alert_not_found": "Bu ogohlantirish endi mavjud emas.",
    "err_invalid_threshold": (
        "Qiymat ruxsat etilgan oraliqdan tashqarida. Narx: $0.01 dan $1,000,000 gacha. "
        "Foiz: 0.1% dan 50% gacha."
    ),
    "cmd_price": "Narx va bugungi o‘zgarish",
    "cmd_market": "AQSh bozori sharhi",
    "cmd_watchlist": "Kuzatuv ro‘yxati",
    "cmd_add": "Ro‘yxatga aksiya qo‘shish",
    "cmd_remove": "Ro‘yxatdan aksiyani olib tashlash",
    "cmd_alert": "Narx ogohlantirishini yaratish",
    "cmd_alerts": "Faol ogohlantirishlar",
    "cmd_lang": "Tilni o‘zgartirish",
    "cmd_help": "Barcha buyruqlar",
    "cmd_unlink": "Telegram hisobini uzish",

    # --- superadmin ---
    "adm_ask_totp": "🔐 Joriy 6 xonali 2FA kodingizni yuboring. Xabaringizni darhol o‘chiraman.",
    "adm_ask_password": "🔐 Admin parolini yuboring. Xabaringizni darhol o‘chiraman.",
    "adm_unlocked": "🔓 Admin {minutes} daqiqaga ochildi.\n\n{commands}",
    "adm_already": "🔓 Admin ochiq ({minutes} daqiqa qoldi).\n\n{commands}",
    "adm_commands": (
        "/status – holat\n/invite [kun] [izoh] – yangi taklif havolasi\n/invites – ishlatilmagan takliflar\n"
        "/revoke ID – taklifni bekor qilish\n/requests – kutilayotgan so‘rovlar\n/lock – hozir yopish\n/stats – bugungi raqamlar\n/users – barcha foydalanuvchilar\n/user EMAIL – bitta foydalanuvchi va amallar\n/audit – oxirgi audit yozuvlari\n/broadcast MATN – foydalanuvchilarga e’lon"
    ),
    "adm_wrong": "❌ Kod noto‘g‘ri. Qayta yuboring yoki /admin bilan boshlang.",
    "adm_lockout": "⛔ Juda ko‘p noto‘g‘ri koddan keyin admin {minutes} daqiqaga yopildi.",
    "adm_locked": "🔒 Yopiq. Ochish uchun /admin yuboring.",
    "adm_need_2fa": "Avval saytda 2FA ni yoqing (Sozlamalar → Ikki bosqichli autentifikatsiya).",
    "adm_need_password": "Admin paroli hali yo‘q: serverda scripts/admin.sh set-password bilan o‘rnating.",
    "adm_lock_done": "🔒 Admin yopildi.",
    "adm_invite_usage": "Foydalanish: <code>/invite [kun 1-90] [izoh]</code>, masalan <code>/invite 7 Dana uchun</code>",
    "adm_invite_created": "🎟 Taklif (bir martalik, {expiry}):\n{link}\n\nBu xabarni o‘sha odamga yuboring.",
    "adm_expires_days": "{days} kun amal qiladi",
    "adm_no_expiry": "muddatsiz",
    "adm_invites_none": "Ishlatilmagan taklif yo‘q.",
    "adm_invites_title": "<b>Ishlatilmagan takliflar</b> (bekor qilish: /revoke ID)",
    "adm_revoke_usage": "Foydalanish: <code>/revoke ID</code> (/invites dagi dastlabki 8 belgi)",
    "adm_revoked": "{id} taklifi bekor qilindi.",
    "adm_invite_gone": "Bunday ID li ishlatilmagan taklif yo‘q.",
    "adm_requests_none": "Kutilayotgan so‘rov yo‘q.",
    "adm_request": "📩 <b>{name}</b> ({email}){tg}{account}\n{reason}",
    "adm_has_account": "\n⚠️ bu email bilan hisob allaqachon bor",
    "adm_approved": "✅ Tasdiqlandi: {name}",
    "adm_approved_link": "🎟 {name} uchun taklif (bir martalik, 14 kun):\n{link}\n\nBu xabarni unga yuboring.",
    "adm_rejected": "❌ Rad etildi: {name}",
    "adm_request_done": "Allaqachon hal qilingan.",
    "btn_approve": "Tasdiqlash",
    "btn_reject": "Rad etish",
    # --- v1.1.1 ---
    "notify_off_done": "🔕 E’lonlar o‘chirildi. Narx ogohlantirishlari kelaveradi. Qayta yoqish: /notify_on",
    "notify_on_done": "🔔 E’lonlar yoqildi. O‘chirish: /notify_off",
    "adm_users_title": "<b>Foydalanuvchilar</b> ({total}) · sahifa {page}/{pages}",
    "adm_last_login": "oxirgi kirish",
    "adm_user_usage": "Foydalanish: <code>/user email@example.com</code>",
    "adm_user": "👤 <b>{email}</b>\n{name} · {status} · {role}\nyaratilgan {created}\noxirgi kirish {last_login}\n2FA {two_fa} · Telegram {telegram} · e’lonlar {announcements} · {language}\nsessiyalar {sessions} · ogohlantirishlar {alerts} · ro‘yxatlar {watchlists}",
    "adm_active": "faol",
    "adm_disabled": "o‘chirilgan",
    "adm_yes": "ha",
    "adm_no": "yo‘q",
    "adm_user_not_found": "Bu email bilan hisob yo‘q.",
    "adm_not_self": "Superadminning o‘z hisobi uchun emas (serverdagi CLI dan foydalaning).",
    "adm_confirm_expired": "Bu tugmaning muddati tugagan. Qaytadan boshlang.",
    "adm_confirm_disable": "<b>{email}</b> o‘chirilsinmi? U hamma joydan chiqariladi va kira olmaydi. ({minutes} daqiqa amal qiladi.)",
    "adm_confirm_enable": "<b>{email}</b> qayta yoqilsinmi? ({minutes} daqiqa amal qiladi.)",
    "adm_confirm_revoke": "<b>{email}</b> barcha sessiyalardan chiqarilsinmi? ({minutes} daqiqa amal qiladi.)",
    "adm_confirm_reset": "<b>{email}</b> uchun bir martalik parolni tiklash havolasi yaratilsinmi? Eski havolalar ishlamay qoladi. ({minutes} daqiqa amal qiladi.)",
    "adm_done_disable": "⛔ O‘chirildi: {email}",
    "adm_done_enable": "✅ Yoqildi: {email}",
    "adm_done_revoke": "🚪 {email}: {count} ta sessiya yakunlandi.",
    "adm_done_reset": "🔑 {email} uchun tiklash havolasi (bir martalik, {expires} gacha):\n{link}\n\nUni o‘zingiz yuboring. Havolaga ega har kim parolni o‘rnatishi mumkin.",
    "adm_audit_title": "<b>Audit jurnali</b> (oxirgi 15 ta)",
    "adm_audit_none": "Hali audit yozuvlari yo‘q.",
    "adm_broadcast_usage": "Foydalanish: <code>/broadcast matningiz</code>\nE’lonlarni o‘chirmagan, Telegram ulangan foydalanuvchilarga yuboriladi. Avval namuna ko‘rsatiladi.",
    "adm_broadcast_preview": "📢 <b>Namuna</b>, {count} kishiga ({minutes} daqiqa amal qiladi):\n\n{text}",
    "adm_broadcast_queued": "📢 {count} kishi uchun navbatga qo‘yildi. Keyingi daqiqalarda yuboriladi.",
    "adm_broadcast_limit": "Bugun e’lonlar juda ko‘p. Ertaga urinib ko‘ring.",
    "adm_broadcast_too_long": "Juda uzun (ko‘pi bilan 1000 belgi).",
    "btn_disable": "⛔ O‘chirish",
    "btn_enable": "✅ Yoqish",
    "btn_revoke_sessions": "🚪 Sessiyalarni yakunlash",
    "btn_reset_link": "🔑 Tiklash havolasi",
    "btn_confirm": "✅ Tasdiqlash",
    # --- paper trading (virtual money only) and /forgot, v1.2.0 ---
    'paper_banner': '🧪 <b>Simulyatsiya · virtual pul</b>',
    'paper_summary': 'Kapital <b>{equity}</b> · foyda/zarar {pnl} ({pct})\nPul {cash} · mavjud {available}',
    'paper_positions': '<b>Pozitsiyalar</b>',
    'paper_position': '<b>{symbol}</b> {qty} @ {avg} · hozir {price} · {pnl} ({pct})',
    'paper_no_positions': 'Hali pozitsiyalar yo‘q. Sinab ko‘ring: <code>/buy AAPL 10</code>.',
    'paper_pending_count': '⏳ Kutilayotgan buyruqlar: {count} ta: /orders',
    'paper_market_open': '🟢 AQSh bozori ochiq, {time} da yopiladi',
    'paper_market_closed': '🔴 AQSh bozori yopiq, {time} da ochiladi',
    'paper_help_short': '/buy AAPL 10 · /sell AAPL 5 · /orders · /reset',
    'paper_confirm_buy': '<b>{qty} ta {symbol}</b> ({name}) sotib olinsinmi?',
    'paper_confirm_sell': '<b>{qty} ta {symbol}</b> ({name}) sotilsinmi?',
    'paper_est_quote': 'Kotirovka {quote} · taxminiy narx {price} (sirpanish bilan)',
    'paper_est_total': 'Summa {amount} · komissiya {fee} · <b>jami {total}</b>',
    'paper_est_reserve': 'Kutish vaqtida band qilinadi: {reserve}',
    'paper_fill_rule': '{time} dan keyingi birinchi yangi narxda bajariladi (faqat bozor soatlarida). Virtual pul: hech narsa haqiqatda sotib olinmaydi yoki sotilmaydi.',
    'paper_side_buy': 'SOTIB OLISH',
    'paper_side_sell': 'SOTISH',
    'paper_status_pending': 'kutilmoqda',
    'paper_status_filled': 'bajarildi',
    'paper_status_rejected': 'rad etildi',
    'paper_status_cancelled': 'bekor qilindi',
    'paper_status_expired': 'muddati tugadi',
    'paper_fills_after': '{time} dan keyin',
    'paper_no_orders': 'Hali buyruqlar yo‘q.',
    'paper_orders_title': '<b>Oxirgi buyruqlaringiz</b>',
    'paper_cancel_hint': 'Kutilayotgan buyruqni bekor qilish: <code>/cancel ID</code>',
    'paper_buy_usage': 'Foydalanish: <code>/buy AAPL 10</code> (butun aksiyalar, AQSh aksiyalari). Faqat virtual pul.',
    'paper_sell_usage': 'Foydalanish: <code>/sell AAPL 5</code> (sizdagi butun aksiyalar). Faqat virtual pul.',
    'paper_cancel_usage': 'Foydalanish: <code>/cancel ID</code> (/orders dagi raqam)',
    'paper_cancelled': '🗑 Bekor qilindi: {order}',
    'paper_reset_confirm': '🧪 Simulyatsiyani yangi virtual pul bilan qaytadan boshlaymizmi? Joriy portfel arxivlanadi, kutilayotgan buyruqlar bekor qilinadi. 30 kunda qolgan qayta boshlashlar: {left}.',
    'paper_dismissed': 'Bekor qilindi. Hech narsa o‘zgarmadi.',
    'paper_reset_done': '🧪 Tayyor: yangi virtual portfel. /paper yuboring.',
    'paper_placed': '⏳ Buyruq qabul qilindi (simulyatsiya): {order}\nBajarilganda xabar beraman.',
    'paper_ok': 'Tayyor',
    'btn_paper_confirm': '✅ Tasdiqlash (simulyatsiya)',
    'forgot_link': '🔑 <b>Parolni tiklash</b>\nYangi parol o‘rnatish uchun bu havolani {minutes} daqiqa ichida oching (bir marta ishlaydi):\n{link}\n\n<i>Havolani hech kimga bermang. Siz so‘ramagan bo‘lsangiz, e’tibor bermang.</i>',
    'cmd_paper': 'Virtual portfel (simulyatsiya)',
    'cmd_forgot': 'Parolni tiklash havolasi',
    'err_paper_disabled': 'Virtual savdo hali mavjud emas.',
    'err_paper_us_only': 'Virtual savdo faqat AQSh aksiyalari (NYSE, NASDAQ) uchun.',
    'err_paper_bad_qty': 'Faqat butun aksiyalar, 1 dan 1 000 000 gacha.',
    'err_paper_no_quote': 'Hozir narx yo‘q. Bir daqiqadan keyin urinib ko‘ring.',
    'err_paper_daily_limit': 'Bugungi buyruqlar chegarasiga yetdingiz. Ertaga urinib ko‘ring.',
    'err_paper_pending_limit': 'Kutilayotgan buyruqlar juda ko‘p. Bajarilishini kuting yoki /cancel qiling.',
    'err_paper_position_limit': 'Turli aksiyalar juda ko‘p. Avval birini soting.',
    'err_paper_insufficient_cash': 'Bu buyruq uchun virtual pul yetarli emas.',
    'err_paper_insufficient_shares': 'Sotish uchun aksiyalar yetarli emas (kutilayotgan sotuvlar ham hisoblanadi).',
    'err_paper_order_not_found': 'Bunday buyruq yo‘q. /orders ni ko‘ring.',
    'err_paper_order_not_pending': 'Bu buyruq endi kutilmayapti.',
    'err_paper_reset_limit': 'Oxirgi 30 kundagi barcha qayta boshlashlardan foydalandingiz.',
    'err_paper_conflict': 'Portfelingiz o‘zgardi. Qaytadan urinib ko‘ring.',
    'err_confirm_expired': 'Bu tugmaning muddati tugagan. Qaytadan boshlang.',
    'err_cannot_reset_superadmin': 'Superadmin hisobi uchun emas: server CLI dan foydalaning.',
}
