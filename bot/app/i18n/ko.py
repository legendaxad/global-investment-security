"""Korean messages. Missing keys fall back to English."""

MESSAGES: dict[str, str] = {
    "lang_name": "한국어",
    "welcome": (
        "👋 <b>Global Investment &amp; Security에 오신 것을 환영합니다!</b>\n\n"
        "미국 주식의 지연 시세, 관심 종목, 가격 알림을 보여 드립니다. "
        "조회와 분석 전용이며 매매 기능은 없습니다.\n\n"
        "<b>계정 연결</b>\n"
        "1. 웹사이트에 로그인한 뒤 설정 → 텔레그램을 여세요.\n"
        "2. “텔레그램 연결”을 눌러 링크를 열거나 <code>/link 코드</code>를 보내 주세요.\n\n"
        "전체 명령어는 /help 를 보내 주세요."
    ),
    "help": (
        "<b>명령어</b>\n"
        "/price AAPL – 시세와 오늘의 등락\n"
        "/market – 미국 시장 개요 (SPY, QQQ, DIA)\n"
        "/watchlist – 관심 종목\n"
        "/add MSFT – 관심 종목에 추가\n"
        "/remove MSFT – 관심 종목에서 삭제\n"
        "/alert AAPL &gt; 200 – 가격 알림 (&lt; 180, +5%, -5%도 가능)\n"
        "/alerts – 활성 알림\n"
        "/lang en|uz|ko|ru – 언어\n"

        "/notify_off | /notify_on – 공지 끄기 / 켜기\n"
        "/unlink – 이 텔레그램 계정 연결 해제\n"
        "/link 코드 – 계정 연결"
    ),
    "linked": "✅ 연결되었습니다! 안녕하세요, <b>{name}</b>님.\n/price AAPL 또는 /help 를 사용해 보세요.",
    "link_usage": "웹사이트의 8자리 코드를 보내 주세요. 예:\n<code>/link ABCD2345</code>",
    "symbol_usage": "종목 코드를 보내 주세요. 예: <code>/{command} AAPL</code>",
    "alert_usage": (
        "알림 형식을 이해하지 못했습니다. 예시:\n"
        "<code>/alert AAPL &gt; 200</code> – 가격이 $200 이상\n"
        "<code>/alert AAPL &lt; 180</code> – 가격이 $180 이하\n"
        "<code>/alert AAPL +5%</code> – 오늘 5% 상승\n"
        "<code>/alert AAPL -5%</code> – 오늘 5% 하락"
    ),
    "lang_usage": "언어를 선택하세요: <code>/lang en</code>, <code>/lang uz</code>, <code>/lang ko</code>, <code>/lang ru</code>",
    "unknown": "알 수 없는 명령어입니다. /help 를 보내 사용 가능한 명령어를 확인하세요.",
    "delayed": "지연",
    "as_of": "{time} 기준",
    "day_range": "일중 범위",
    "prev_close": "전일 종가",
    "stale_note": "⚠️ 실시간 데이터를 가져올 수 없어 마지막으로 확인된 가격을 표시합니다.",
    "no_price": "가격 없음",
    "disclaimer": "지연된 데이터입니다. 교육용 정보이며 투자 조언이 아닙니다.",
    "market_title": "📊 <b>미국 시장</b> (지수 ETF)",
    "watchlist_title": "⭐ <b>{name}</b> ({count})",
    "watchlist_empty": "관심 종목이 비어 있습니다. 종목 추가: <code>/add AAPL</code>",
    "btn_price": "📈 {symbol}",
    "btn_remove": "✖ 삭제",
    "added": "✅ <b>{symbol}</b> ({name})을(를) 관심 종목에 추가했습니다.",
    "removed": "🗑 <b>{symbol}</b>을(를) 관심 종목에서 삭제했습니다.",
    "cond_price_above": "{symbol} {value} 이상",
    "cond_price_below": "{symbol} {value} 이하",
    "cond_pct_change_up": "{symbol} 오늘 {value} 이상 상승",
    "cond_pct_change_down": "{symbol} 오늘 {value} 이상 하락",
    "alert_created": "🔔 알림 설정: <b>{condition}</b>\n현재 가격: {price}\n조건이 충족되면 여기로 알려 드립니다.",
    "alerts_title": "🔔 <b>활성 알림</b> ({count})",
    "alerts_empty": "활성 알림이 없습니다. 새로 만들기: <code>/alert AAPL &gt; 200</code>",
    "alert_line": "{n}. {condition} · 현재 {price}",
    "btn_pause": "⏸ 일시정지 {n}",
    "btn_delete": "🗑 삭제 {n}",
    "alert_paused": "⏸ 알림을 일시정지했습니다.",
    "alert_deleted": "🗑 알림을 삭제했습니다.",
    "lang_set": "✅ 언어: 한국어",
    "unlink_confirm": "이 텔레그램 계정의 연결을 해제할까요? 더 이상 여기로 알림이 오지 않습니다.",
    "btn_unlink_yes": "예, 해제",
    "btn_cancel": "취소",
    "unlinked": "완료: 이 텔레그램 계정의 연결이 해제되었습니다. 새 코드로 언제든 다시 연결할 수 있습니다.",
    "cancelled": "취소했습니다.",
    "err_not_linked": (
        "텔레그램 계정이 아직 연결되지 않았습니다. 웹사이트(설정 → 텔레그램)에서 코드를 받은 뒤 "
        "<code>/link 코드</code>를 보내 주세요."
    ),
    "err_rate_limited": "요청이 너무 많습니다. 1분 후에 다시 시도해 주세요.",
    "err_unavailable": "서비스를 일시적으로 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    "err_generic": "문제가 발생했습니다. 다시 시도해 주세요.",
    "err_not_found": "찾을 수 없습니다.",
    "err_invalid": "입력이 올바르지 않습니다.",
    "err_invalid_code": "코드가 올바르지 않거나 만료되었습니다. 웹사이트에서 새 코드를 받아 주세요.",
    "err_already_linked": "이 텔레그램 계정은 다른 사용자에게 연결되어 있습니다. 먼저 그쪽에서 연결을 해제해 주세요.",
    "err_symbol_not_found": "종목을 찾을 수 없습니다. NASDAQ과 NYSE에 상장된 주식과 ETF를 지원합니다.",
    "err_already_in_watchlist": "이미 관심 종목에 있는 종목입니다.",
    "err_watchlist_full": "관심 종목이 가득 찼습니다. 먼저 종목을 삭제해 주세요.",
    "err_not_in_watchlist": "관심 종목에 없는 종목입니다.",
    "err_alert_limit": "활성 알림 개수 한도에 도달했습니다. 먼저 알림을 일시정지하거나 삭제해 주세요.",
    "err_alert_not_found": "해당 알림이 더 이상 존재하지 않습니다.",
    "err_invalid_threshold": "허용 범위를 벗어난 값입니다. 가격: $0.01 ~ $1,000,000, 비율: 0.1% ~ 50%.",
    "cmd_price": "시세와 오늘의 등락",
    "cmd_market": "미국 시장 개요",
    "cmd_watchlist": "관심 종목",
    "cmd_add": "관심 종목에 추가",
    "cmd_remove": "관심 종목에서 삭제",
    "cmd_alert": "가격 알림 만들기",
    "cmd_alerts": "활성 알림",
    "cmd_lang": "언어 변경",
    "cmd_help": "전체 명령어",
    "cmd_unlink": "텔레그램 연결 해제",
    # --- v1.1.1 ---
    "notify_off_done": "🔕 공지를 껐습니다. 가격 알림은 계속 받습니다. 다시 켜기: /notify_on",
    "notify_on_done": "🔔 공지를 켰습니다. 끄기: /notify_off",
}
