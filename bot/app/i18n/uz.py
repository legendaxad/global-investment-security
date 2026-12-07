"""Uzbek (Latin script) messages. Must have every key in en.py."""

MESSAGES: dict[str, str] = {
    "lang_name": "O‘zbekcha",
    "welcome": (
        "👋 <b>Global Investment &amp; Security’ga xush kelibsiz!</b>\n\n"
        "Men AQSh aksiyalarining kechiktirilgan narxlarini, kuzatuv ro‘yxatingizni va narx "
        "ogohlantirishlaringizni ko‘rsataman. Faqat kuzatish va tahlil uchun: savdo yo‘q.\n\n"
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
        "/lang en|uz|ko|ru – til\n"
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
}
