"""화면 캡처 (Playwright headless). 서버(run.bat)가 켜져 있어야 한다.

python poc/shots.py            # 검색·새 제안서·대장 화면 → poc/shots/*.png
python poc/shots.py --chat "질문"   # 대장 + 오른쪽 채팅에 실제로 묻고 답을 받은 화면 (Claude CLI 사용)
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "poc" / "shots"
BASE = "http://127.0.0.1:8700"


def _browser(p):
    try:
        return p.chromium.launch()
    except Exception:
        return p.chromium.launch(channel="msedge")


def _open(page, w=1600, h=1000, main_w=None):
    page.set_viewport_size({"width": w, "height": h})
    page.goto(BASE)
    page.evaluate("""(mw) => { try { localStorage.setItem('erp_main_off','0');
        if (mw) localStorage.setItem('erp_chat_w', String(mw)); else localStorage.removeItem('erp_chat_w'); } catch(e){} }""", main_w)
    page.goto(BASE)
    page.wait_for_selector("#nav a")


def tab(page, label):
    page.click(f"#nav a:has-text('{label}')")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    chat_q = sys.argv[sys.argv.index("--chat") + 1] if "--chat" in sys.argv else None
    with sync_playwright() as p:
        b = _browser(p)
        page = b.new_page(device_scale_factor=1.5)
        if chat_q:
            _open(page, 1600, 980, 560)
            tab(page, "문서대장")
            page.wait_for_selector("table tbody tr")
            page.fill("#input", chat_q)
            page.click("#send")
            t0 = __import__("time").time()
            page.wait_for_selector("#send:not([disabled])", timeout=1_200_000)
            page.wait_for_timeout(800)
            name = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "5_chat.png"
            page.screenshot(path=str(OUT / name))
            print(name, "답 받기까지 초:", round(__import__("time").time() - t0, 1))
            b.close()
            return
        _open(page, 1600, 1000, 380)
        page.click("#toggleChat")  # 채팅 닫고 본체 넓게
        tab(page, "검색")
        page.wait_for_selector("#xq")
        page.fill("#xq", "계약서를")
        page.check("#xf") if False else None
        page.click("#xgo")
        page.wait_for_selector(".x-hit")
        # 스캔본 결과가 화면에 보이도록 OCR 결과만 먼저 보여 주는 필터는 쓰지 않는다 — 첫 화면 그대로
        page.screenshot(path=str(OUT / "3_search.png"))
        tab(page, "새 제안서")
        page.wait_for_selector(".x-sec")
        page.screenshot(path=str(OUT / "1_proposal_tab.png"), full_page=True)
        tab(page, "대시보드")
        page.wait_for_selector(".card .value")
        page.screenshot(path=str(OUT / "0_dashboard.png"))
        w = b.new_page(device_scale_factor=1.5)
        w.set_viewport_size({"width": 1000, "height": 1250})
        w.goto(BASE + "/api/x/output/wiki/ODA_LMS_구축_제안_노하우.html")
        w.screenshot(path=str(OUT / "4_wiki.png"))
        b.close()
    print("ok", OUT)


if __name__ == "__main__":
    main()
