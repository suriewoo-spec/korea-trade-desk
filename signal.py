"""나스닥100 1년 고점 -15% 신호: 알림 + 사이트 데이터 갱신.

규칙: 나스닥100 지수(^NDX) 종가가 최근 252거래일 최고가의 85% 이상이면 '보유', 미만이면 '현금'.
신호가 바뀐 날에만 ntfy로 푸시를 보내고, 매주 토요일에는 작동 확인 메시지를 보낸다.
매 실행마다 docs/data.json 을 새로 써서 사이트가 최신 값을 보여주게 한다.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import yfinance as yf

TOPIC = os.environ.get("NTFY_TOPIC", "")
ROOT = Path(__file__).parent
STATE = ROOT / "state.json"
DATA = ROOT / "docs" / "data.json"
THRESHOLD = 0.85


def push(title: str, body: str, priority: str = "default", tags: str = "") -> None:
    if not TOPIC:
        print(f"[알림 생략] {title}: {body}")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{TOPIC}",
        data=body.encode("utf-8"),
        headers={"Title": title.encode("utf-8"), "Priority": priority, "Tags": tags},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def main() -> None:
    try:
        px = yf.download("^NDX", period="3y", progress=False, auto_adjust=True)["Close"].squeeze().dropna()
        if len(px) < 260:
            raise RuntimeError(f"데이터가 부족해요 ({len(px)}일)")
    except Exception as e:  # 데이터를 못 받으면 알림으로 알려서 놓치지 않게 한다
        push("신호 확인 실패", f"나스닥 데이터를 받지 못했어요: {e}. 사이트에서 직접 확인해 주세요.", "high", "warning")
        raise

    high = px.rolling(252).max()
    df = px.to_frame("close").assign(high=high).dropna().tail(504)
    df["on"] = df["close"] >= df["high"] * THRESHOLD

    last = df.iloc[-1]
    date = df.index[-1].strftime("%Y-%m-%d")
    close, hi = float(last["close"]), float(last["high"])
    floor = hi * THRESHOLD
    state = "보유" if bool(last["on"]) else "현금"
    gap = (close / hi - 1) * 100
    to_flip = (floor / close - 1) * 100

    on = df["on"].tolist()
    i = len(on) - 1
    while i > 0 and on[i - 1] == on[-1]:
        i -= 1
    since = df.index[i].strftime("%Y-%m-%d") if i > 0 else df.index[0].strftime("%Y-%m-%d") + " 이전"
    window = px.tail(252)
    high_date = window.idxmax().strftime("%Y-%m-%d")

    changes = []
    for k in range(1, len(df)):
        if on[k] != on[k - 1]:
            r = df.iloc[k]
            changes.append({"date": df.index[k].strftime("%Y-%m-%d"), "state": "보유" if on[k] else "현금",
                            "close": round(float(r["close"])), "gap": round((float(r["close"]) / float(r["high"]) - 1) * 100, 1)})
    changes.reverse()

    DATA.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "date": date, "state": state, "close": round(close), "high": round(hi), "highDate": high_date,
        "floor": round(floor), "gap": round(gap, 1), "toFlip": round(to_flip, 1), "since": since,
        "changes": changes[:20],
        "series": [[d.strftime("%Y-%m-%d"), round(float(c), 1), round(float(h), 1)]
                   for d, c, h in zip(df.index[-252:], df["close"].tail(252), df["high"].tail(252))],
    }, ensure_ascii=False, separators=(",", ":")))

    prev = json.loads(STATE.read_text()) if STATE.exists() else {}
    if prev.get("date") == date:
        print(f"{date} 이미 처리함 ({state}), 사이트 데이터만 갱신")
        return

    detail = (
        f"{date} 나스닥100 종가 {close:,.0f}\n"
        f"1년 최고가 {hi:,.0f} 대비 {gap:+.1f}%\n"
        f"보유 하한선(최고가의 85%) {floor:,.0f}"
    )

    if prev and prev.get("state") != state:
        if state == "보유":
            push("매수 신호: TQQQ 보유로 전환",
                 detail + "\n\n다음 거래일에 모아 둔 현금으로 TQQQ를 매수하는 신호예요.", "urgent", "green_circle")
        else:
            push("매도 신호: 현금으로 전환",
                 detail + "\n\n다음 거래일에 TQQQ를 전부 매도하는 신호예요.", "urgent", "red_circle")
    elif not prev:
        push("신호 알림 시작", detail + f"\n\n현재 신호: {state}. 앞으로 신호가 바뀌는 날 알려 드려요.", "default", "bell")
    elif datetime.now(timezone.utc).weekday() == 5:  # 토요일 작동 확인
        push(f"주간 확인: 현재 {state}", detail + f"\n\n{to_flip:+.1f}% 움직이면 신호가 바뀌어요.", "low", "calendar")

    STATE.write_text(json.dumps({"date": date, "state": state, "close": round(close, 2),
                                 "high252": round(hi, 2), "gap": round(gap, 2)}, ensure_ascii=False, indent=1))
    print(f"{date} {state} 종가 {close:,.0f} 고점대비 {gap:+.1f}%")


if __name__ == "__main__":
    sys.exit(main())
