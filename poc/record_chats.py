"""데모용 채팅 녹화 — 실행 중인 앱(/api/chat)에 실제로 묻고, 돌아온 이벤트(도구 호출·답)를 그대로 저장한다.

python poc/record_chats.py  → poc/demo/chats.json
정적 데모(Vercel)는 AI를 부를 수 없으므로 이 기록을 다시 보여 준다.
"""
from __future__ import annotations

import json
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8700"
QUESTIONS = [
    "베트남 2024 결과보고 어디 있어?",
    "AI 교육 제안에서 수주한 문단 보여 줘",
    "DOC-0182 RFP 자격요건 되나? Go/No-Go 의견 줘",
]


def ask(q: str) -> dict:
    body = json.dumps({"message": q, "session": str(uuid.uuid4()), "provider": "claude", "mode": "ask"}).encode()
    req = urllib.request.Request(BASE + "/api/chat", data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    events = []
    with urllib.request.urlopen(req, timeout=900) as r:
        buf = ""
        for raw in r:
            buf += raw.decode("utf-8")
            while "\n\n" in buf:
                chunk, buf = buf.split("\n\n", 1)
                if chunk.startswith("data: "):
                    try:
                        events.append(json.loads(chunk[6:]))
                    except json.JSONDecodeError:
                        pass
    return {"question": q, "seconds": round(time.time() - t0, 1), "recorded": time.strftime("%Y-%m-%d %H:%M"), "events": events}


if __name__ == "__main__":
    out = [ask(q) for q in QUESTIONS]
    p = ROOT / "poc" / "demo" / "chats.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for c in out:
        print(c["question"], c["seconds"], "초", len(c["events"]), "이벤트")
