"""둘러보기 영상 녹화 — 헤드리스 브라우저 화면 녹화 + 장면별 내레이션(wav) 합치기 → mp4.

python poc/record_video.py http://127.0.0.1:8811 report/보낼파일/시연영상.mp4
  - 내레이션: poc/shots/_vo/s1.wav … (poc/demo/narration.json 을 TTS로 합성해 둔 것). 없으면 무음 영상.
  - 실제 모니터·마우스는 쓰지 않는다 (보이지 않는 브라우저에서 녹화).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8811"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "poc" / "shots" / "demo.mp4"
TMP = ROOT / "poc" / "shots" / "_video"
VO = ROOT / "poc" / "shots" / "_vo"
SCENES = [s["id"] for s in json.loads((ROOT / "poc" / "demo" / "narration.json").read_text(encoding="utf-8"))]


def dur(p: Path) -> float:
    if not p.exists():
        return 3.0
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 3)


def main():
    shutil.rmtree(TMP, ignore_errors=True)
    W, H = 1440, 860
    starts: dict[str, float] = {}
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(TMP), record_video_size={"width": W, "height": H})
        pg = ctx.new_page()
        t0 = time.time()
        state = {"sid": None}

        def scene(sid):
            # 앞 장면이 내레이션 길이만큼 머물렀는지 맞춘 뒤 다음 장면 시작
            if state["sid"]:
                prev = state["sid"]
                end = starts[prev] + dur(VO / f"{prev}.wav") + 0.7
                left = end - (time.time() - t0)
                if left > 0:
                    pg.wait_for_timeout(int(left * 1000))
            starts[sid] = time.time() - t0
            state["sid"] = sid

        def nav(label, wait):
            pg.click(f"#nav a:has-text('{label}')")
            pg.wait_for_selector(wait)
            pg.wait_for_timeout(600)

        def search(q):
            pg.fill("#xq", "")
            pg.focus("#xq")
            for ch in q:  # 영문·한글 섞인 검색어는 키 흉내(type) 대신 글자를 직접 넣는다
                pg.keyboard.insert_text(ch)
                pg.wait_for_timeout(110)
            pg.click("#xgo")
            pg.wait_for_function("q => { const r = document.querySelector('#xres'); return r && r.querySelector('.x-hit') && document.querySelector('#xq').value === q && !r.innerText.includes('찾는 중'); }", arg=q, timeout=60_000)

        pg.goto(BASE)
        pg.evaluate("() => { try { localStorage.setItem('erp_main_off','0'); localStorage.setItem('erp_chat_w','480'); } catch(e){} }")
        pg.goto(BASE)
        pg.wait_for_selector(".card .value")
        scene("s1")
        pg.click("#toggleChat")  # 검색·새 제안서는 넓게
        scene("s2")
        nav("검색", "#xq")
        search("계약서를")
        scene("s3")
        search("LMS구축")
        scene("s4")
        search("현지 파트너 3단계")
        pg.wait_for_timeout(1200)
        pg.locator("[data-txt]").first.click()
        scene("s5")
        nav("새 제안서", ".x-sec")
        pg.wait_for_timeout(5000)
        for _ in range(3):
            pg.mouse.move(700, 500)
            pg.mouse.wheel(0, 380)
            pg.wait_for_timeout(1700)
        scene("s6")
        pg.evaluate("() => window.scrollTo(0,0)")
        pg.evaluate("() => document.querySelector('#main').scrollTo(0,0)")
        pg.select_option("#xsel", index=0)
        pg.wait_for_selector(".x-sec")
        pg.wait_for_timeout(4500)
        pg.mouse.move(700, 500)
        pg.mouse.wheel(0, 600)
        scene("s7")
        pg.click("#toggleChat")
        nav("문단은행", "table tbody tr")
        pg.wait_for_timeout(4000)
        nav("문서대장", "table tbody tr")
        for sid, i in (("s8", 0), ("s9", 2)):
            scene(sid)
            pg.click(f"#examples button >> nth={i}")
            pg.wait_for_selector("#send:not([disabled])", timeout=90_000)
            pg.wait_for_timeout(1500)
            pg.evaluate("() => { const m = document.querySelector('#msgs'); m.scrollTo({top: m.scrollHeight, behavior: 'smooth'}); }")
        scene("_end")
        pg.wait_for_timeout(1500)
        total = time.time() - t0
        video = pg.video.path()
        ctx.close()
        b.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    clips = [(sid, VO / f"{sid}.wav") for sid in SCENES if (VO / f"{sid}.wav").exists()]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", video]
    for _, c in clips:
        cmd += ["-i", str(c)]
    if clips:
        parts = [f"[{k + 1}]adelay={int((starts[sid] + 0.3) * 1000)}:all=1[a{k}]" for k, (sid, _) in enumerate(clips)]
        mix = "".join(f"[a{k}]" for k in range(len(clips))) + f"amix=inputs={len(clips)}:normalize=0,apad[a]"
        cmd += ["-filter_complex", ";".join(parts) + ";" + mix, "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26", "-preset", "medium", "-movflags", "+faststart", str(OUT)]
    subprocess.run(cmd, check=True)
    print("영상:", OUT, f"{OUT.stat().st_size / 1e6:.1f}MB, {total:.0f}초, 내레이션 {len(clips)}개",
          {k: round(v, 1) for k, v in starts.items()})


if __name__ == "__main__":
    main()
