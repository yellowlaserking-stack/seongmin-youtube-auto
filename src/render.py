"""장편(20~30분) 건강검진 영상 렌더러.

대본(JSON) -> 의사·간호사 두 AI 진행자 대화 + 영화풍 화면 + 자막 + 음성 -> MP4
사용: python src/render.py queue/xxx.json out.mp4
"""
import sys, os, json, asyncio, subprocess, wave, random
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
import edge_tts
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lipsync

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = os.path.join(ROOT, 'assets')
FONT_DIR = os.environ.get('FONT_DIR', os.path.join(ROOT, '.fonts/package/dist/public/static'))
W, H, FPS = 1920, 1080, 24
BAR = 40  # 위아래 여백(검은 레터박스는 원장님 지시로 없앰 12-15)
GAP = 0.45
NAVY = (18, 52, 96); TEAL = (0, 150, 140); WHITE = (255, 255, 255); MINT = (130, 230, 210)

SPK = {
    'D': {'name': '의사', 'img': 'doctor.png', 'voice': 'en-AU-WilliamMultilingualNeural', 'pitch': '+0Hz', 'rate': '-3%', 'color': (60, 140, 220)},
    'N': {'name': '간호사', 'img': 'nurse.png', 'voice': 'ko-KR-SunHiNeural', 'pitch': '+0Hz', 'rate': '+0%', 'color': (235, 120, 150)},
    'V': {'name': '내레이션', 'img': None, 'voice': os.environ.get('V_NARR', 'ko-KR-HyunsuMultilingualNeural'), 'pitch': os.environ.get('V_NARR_PITCH', '+0Hz'), 'rate': os.environ.get('V_NARR_RATE', '-4%'), 'color': (190, 150, 80)},
    'P': {'name': '사례 속 환자', 'img': None, 'voice': 'ko-KR-HyunsuMultilingualNeural', 'pitch': '+0Hz', 'rate': '+0%', 'color': (200, 150, 60)},
}

# 영상 포맷: 대본 JSON 의 "format" 값. (라벨, 강조색, 챕터 이름)
FORMATS = {
    'talk':      ('의사·간호사 대담', (0, 150, 140), 'CHAPTER'),
    'qa':        ('무엇이든 물어보세요 Q&A', (225, 120, 40), 'QUESTION'),
    'drama':     ('진료실 이야기 · 사례 드라마', (150, 90, 200), 'SCENE'),
    'myth':      ('오해와 진실', (210, 60, 70), 'MYTH'),
    'checklist': ('검진 체크리스트', (40, 140, 70), 'STEP'),
    'lab':       ('결과지 읽기 실습', (40, 110, 200), 'PART'),
    'lecture':   ('의사의 원포인트 강의', (18, 52, 96), 'LESSON'),
    'process':   ('검사 과정 따라가기', (0, 120, 175), 'STEP'),
    'honest':    ('의사의 솔직한 이야기', (90, 70, 60), 'POINT'),
    'signs':     ('놓치면 안 되는 신호', (200, 70, 40), 'SIGN'),
    'interview': ('전문의 인터뷰', (60, 80, 140), 'PART'),
    'ranking':   ('가성비 검사 순위', (200, 140, 20), 'RANK'),
    'mistakes':  ('흔한 실수 카운트다운', (190, 50, 110), 'MISTAKE'),
    'musthave':  ('꼭 받아야 할 검사', (30, 130, 110), 'NO.'),
    # 원장님 12-20 요청: 보내주신 경제 다큐(역사 이야기로 풀어가는 1인 내레이션) 형식, 하루 1편
    'doc':       ('역사로 읽는 건강검진', (196, 150, 70), 'CHAPTER'),
}
# 진행자 세트: 사진(assets/) + 목소리. 대본의 "cast" 번호 또는 id 로 돌려 씀. 모두 가상 인물(업로드 때 합성 콘텐츠로 표시).
# 목소리: 'mm:보이스ID' 는 fal.ai MiniMax 한국어 원어민 고급 음성(FAL_KEY 필요), 그 외는 edge 무료 음성.
# 외국인 억양이 나지 않게 모두 한국어 원어민 음성만 씀.
V_MALE = os.environ.get('V_MALE', 'ko-KR-HyunsuMultilingualNeural')
V_FEMALE = os.environ.get('V_FEMALE', 'ko-KR-SunHiNeural')
V_FEMALE2 = os.environ.get('V_FEMALE2', V_FEMALE)  # 여성 의사가 나올 때 간호사와 겹치지 않게
DOCTORS = [
    ('doctor.png',  V_MALE, '-3%'),
    ('doctor2.png', V_MALE, '-3%'),
    # doctor3(여성 의사)는 원장님 지시(12-15)로 목소리를 남2·여4 두 개로 고정해 출연 제외
    ('doctor4.png', V_MALE, '-3%'),
]
NURSES = [(f'nurse{k}.png', V_FEMALE, '-2%') for k in ['', '2', '3', '4', '5', '6', '7']]
def set_cast(v):
    docs = [d for d in DOCTORS if os.path.exists(os.path.join(A, d[0]))]
    nurs = [n for n in NURSES if os.path.exists(os.path.join(A, n[0]))]
    seed = v.get('cast')
    if seed is None:
        seed = sum(int(c) for c in v['id'] if c.isdigit()) + len(v['id'])
    d = docs[seed % len(docs)]
    ni = (seed // len(docs) + seed) % len(nurs)
    n = nurs[ni]
    SPK['D'].update(img=d[0], voice=d[1], rate=d[2]); SPK['N'].update(img=n[0], voice=n[1], rate=n[2])
    print('cast', d, n, flush=True)

FMT = FORMATS['talk']
def set_format(v):
    global FMT, TEAL
    FMT = FORMATS.get(v.get('format', 'talk'), FORMATS['talk'])
    TEAL = FMT[1]

def font(w, s): return ImageFont.truetype(os.path.join(FONT_DIR, f'Pretendard-{w}.otf'), s)
def sh(c): subprocess.run(c, shell=True, check=True)
def dur(p):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p]).decode().strip())

# ---------- 음성 ----------
async def _tts(text, spk, out, sem):
    async with sem:
        if os.path.exists(out) and os.path.getsize(out) > 1000: return
        s = SPK[spk]
        if s['voice'].startswith('mm:') and not MM_FAILED:
            try:
                await asyncio.to_thread(_minimax, text, s['voice'][3:], s['rate'], out); return
            except Exception as e:
                print('minimax 실패 -> 무료 음성', type(e).__name__, str(e)[:200], flush=True)
                MM_FAILED.append(1)
        if s['voice'].startswith('mm:'):
                s = dict(s, voice=('ko-KR-SunHiNeural' if spk == 'N' or 'Lady' in s['voice'] or 'Woman' in s['voice'] or 'Sister' in s['voice'] else 'ko-KR-HyunsuMultilingualNeural'))
        for i in range(6):
            try:
                c = edge_tts.Communicate(text, s['voice'], rate=s['rate'], pitch=s['pitch'], proxy=os.environ.get('HTTPS_PROXY'))
                await c.save(out); return
            except Exception as e:
                print('tts retry', i, e, flush=True); await asyncio.sleep(3 + i * 3)
        raise RuntimeError('tts failed: ' + text[:30])

def _minimax(text, vid, rate, out):
    import fal_client, requests
    speed = round(1 + int(rate.rstrip('%')) / 100, 2)
    for i in range(4):
        try:
            r = fal_client.subscribe(os.environ.get('TTS_MODEL', 'fal-ai/minimax/speech-02-hd'), arguments={
                'text': text, 'language_boost': 'Korean', 'output_format': 'url',
                'voice_setting': {'voice_id': vid, 'speed': speed, 'vol': 1.0, 'pitch': 0}})
            data = requests.get(r['audio']['url'], timeout=120).content
            open(out, 'wb').write(data); return
        except Exception as e:
            if i == 3: raise
            print('minimax retry', i, str(e)[:120], flush=True); import time; time.sleep(3 + i * 3)

MM_FAILED = []  # fal 잔액 없음 등으로 MiniMax 가 한 번이라도 실패하면 이 영상은 전부 무료 음성으로

async def tts_all(jobs):
    sem = asyncio.Semaphore(6)
    await asyncio.gather(*[_tts(t, s, o, sem) for t, s, o in jobs])
    if MM_FAILED and any(SPK[s]['voice'].startswith('mm:') for _, s, _ in jobs):
        # 목소리가 중간에 섞이지 않게 모든 대사를 무료 음성으로 다시 만듦
        print('MiniMax 실패가 있어 이 영상 전체를 무료 음성(현수·선희)으로 다시 만듦', flush=True)
        for _, _, o in jobs:
            if os.path.exists(o): os.remove(o)
        await asyncio.gather(*[_tts(t, s, o, sem) for t, s, o in jobs])

# ---------- 그림 ----------
def wrap(d, text, f, maxw):
    lines, cur = [], ''
    for word in text.split(' '):
        t = (cur + ' ' + word).strip()
        if d.textlength(t, font=f) <= maxw: cur = t
        else:
            if cur: lines.append(cur)
            cur = word
    if cur: lines.append(cur)
    return lines

def grade(im):
    """영화풍 색보정 + 비네팅"""
    im = im.convert('RGB')
    im = ImageEnhance.Contrast(im).enhance(1.08)
    im = ImageEnhance.Color(im).enhance(0.92)
    a = np.asarray(im).astype(np.float32) / 255
    lum = a.mean(axis=2, keepdims=True)
    teal = np.array([0.0, 0.05, 0.08]); warm = np.array([0.06, 0.02, -0.03])
    a = a + (1 - lum) * teal * 0.6 + lum * warm * 0.6
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    a = a * (1 - 0.35 * np.clip(r - 0.55, 0, 1)[..., None])
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))

LS_ALL = os.environ.get('LIPSYNC_ALL') == '1'  # 1이면 모든 대사에 입모양 (핵심 장면 우선)
LS_PER_VIDEO = float(os.environ.get('LIPSYNC_SEC_PER_VIDEO') or 0)  # 편당 립싱크 초 상한(0=없음)
BGW, BGH = 2112, 1188  # 10% 크게 그려서 천천히 움직이게

def make_doc_bg(zoom=1.0, cx=0.5, cy=0.5, seed=0):
    """다큐 내레이션용 배경: 도시 사진을 빛바랜 세피아·필름 질감으로 (진행자 없음)"""
    im = make_bg('city.png', zoom, cx, cy, blur=3, dark=0.35)
    a = np.asarray(im).astype(np.float32) / 255
    lum = a.mean(axis=2, keepdims=True)
    a = lum * np.array([1.08, 0.94, 0.74]) * 0.85 + a * 0.15
    rs = np.random.RandomState(seed)
    a = a + rs.normal(0, 0.035, a.shape[:2])[..., None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))

def make_bg(src, zoom=1.0, cx=0.5, cy=0.5, blur=0, dark=0.0):
    im = Image.open(os.path.join(A, src)).convert('RGB')
    iw, ih = im.size
    tw, th = iw / zoom, ih / zoom
    tw = min(tw, th * BGW / BGH); th = tw * BGH / BGW
    x0 = min(max(0, cx * iw - tw / 2), iw - tw); y0 = min(max(0, cy * ih - th / 2), ih - th)
    im = im.crop((int(x0), int(y0), int(x0 + tw), int(y0 + th))).resize((BGW, BGH), Image.LANCZOS)
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    im = grade(im)
    if dark: im = ImageEnhance.Brightness(im).enhance(1 - dark)
    return im

def letterbox(d):
    return  # 위아래 검은 띠 없음 (원장님 지시 12-15)

def badge(d):
    f2 = font('Bold', 26); t2 = '안산 성민의원 건강 채널'
    w2 = d.textlength(t2, font=f2)
    d.rounded_rectangle((W - 40 - w2 - 40, BAR + 24, W - 40, BAR + 72), 24, fill=(*NAVY, 210))
    d.text((W - 40 - w2 - 20, BAR + 32), t2, font=f2, fill=WHITE)

def chapter_tag(d, ch_no, ch_title):
    f = font('SemiBold', 24)
    t = f'{FMT[2]} {ch_no}  ·  {ch_title}'
    d.text((44, BAR + 86), t, font=f, fill=(230, 240, 250, 230))

def card_extra(im, ch):
    """포맷별 카드: q(질문), myth([오해, 진실]), check(체크리스트), table([[항목, 수치, 기준]]),
    num(큰 번호 '3위' 등 + ct 제목 + b), flow(전체 단계 목록, now=현재 단계 번호)"""
    if ch.get('flow'): return flow_card(im, ch)
    if ch.get('num'): return num_card(im, ch)
    x0, y0, x1 = 1120, BAR + 130, 1860
    d0 = ImageDraw.Draw(im)
    fb = font('SemiBold', 36); fs = font('SemiBold', 32)
    rows = []  # (kind, payload)
    if ch.get('q'):
        rows.append(('q', wrap(d0, ch['q'], font('Bold', 40), x1 - x0 - 150)))
    if ch.get('myth'):
        rows.append(('mx', wrap(d0, ch['myth'][0], fb, x1 - x0 - 160)))
        rows.append(('mo', wrap(d0, ch['myth'][1], fb, x1 - x0 - 160)))
    if ch.get('check'):
        for c in ch['check']: rows.append(('ck', wrap(d0, c, fb, x1 - x0 - 160)))
    if ch.get('table'):
        rows.append(('th', ['항목', '수치', '기준']))
        for r in ch['table']: rows.append(('tr', [str(x) for x in r[:3]]))
    if not rows: return False
    def rh(k, p): return 64 if k in ('th', 'tr') else len(p) * (52 if k == 'q' else 48) + 26
    h = 50 + sum(rh(k, p) for k, p in rows) + 40
    y1 = y0 + h
    s = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(s).rounded_rectangle((x0 + 8, y0 + 14, x1 + 8, y1 + 14), 30, fill=(0, 0, 0, 90))
    im.alpha_composite(s.filter(ImageFilter.GaussianBlur(16)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1, y1), 30, fill=(255, 255, 255, 236))
    d.rounded_rectangle((x0, y0, x0 + 14, y1), 7, fill=(*TEAL, 255))
    y = y0 + 44
    for k, p in rows:
        if k == 'q':
            d.text((x0 + 44, y - 8), 'Q.', font=font('Black', 56), fill=(*TEAL, 255))
            for l in p: d.text((x0 + 120, y), l, font=font('Bold', 40), fill=NAVY); y += 52
        elif k in ('mx', 'mo'):
            col = (210, 60, 70) if k == 'mx' else (40, 150, 90)
            d.rounded_rectangle((x0 + 44, y + 2, x0 + 120, y + 44), 12, fill=(*col, 255))
            d.text((x0 + 56, y + 4), '오해' if k == 'mx' else '진실', font=font('Bold', 28), fill=WHITE)
            for l in p: d.text((x0 + 136, y), l, font=fb, fill=(40, 40, 50)); y += 48
        elif k == 'ck':
            d.rounded_rectangle((x0 + 50, y + 6, x0 + 86, y + 42), 6, outline=(*TEAL, 255), width=4)
            d.line((x0 + 56, y + 24, x0 + 66, y + 36, x0 + 84, y + 8), fill=(*TEAL, 255), width=5)
            for l in p: d.text((x0 + 106, y), l, font=fb, fill=(40, 40, 50)); y += 48
        else:
            xs = (x0 + 44, x0 + 360, x0 + 520)
            f = font('Bold', 30) if k == 'th' else fs
            if k == 'th': d.rectangle((x0 + 30, y - 6, x1 - 20, y + 46), fill=(*TEAL, 40))
            for xx, t in zip(xs, p): d.text((xx, y), t, font=f, fill=NAVY if k == 'th' else (40, 40, 50))
            y += 38; d.line((x0 + 30, y + 14, x1 - 20, y + 14), fill=(210, 215, 225), width=2); y += 26 - 38 + 38
            continue
        y += 26
    return True

def _panel(im, x0, y0, x1, y1):
    s = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(s).rounded_rectangle((x0 + 8, y0 + 14, x1 + 8, y1 + 14), 30, fill=(0, 0, 0, 90))
    im.alpha_composite(s.filter(ImageFilter.GaussianBlur(16)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1, y1), 30, fill=(255, 255, 255, 236))
    d.rounded_rectangle((x0, y0, x0 + 14, y1), 7, fill=(*TEAL, 255))
    return d

def flow_card(im, ch):
    """검사 과정 타임라인: 지난 단계는 체크, 현재 단계는 강조, 다음 단계는 흐리게"""
    steps, now = ch['flow'], ch.get('now', 0)
    x0, y0, x1 = 1180, BAR + 130, 1860
    rowh = min(66, int((min(790, CARD_LIMIT) - y0 - 130) / max(1, len(steps))))
    y1 = y0 + 90 + rowh * len(steps) + 30
    d = _panel(im, x0, y0, x1, y1)
    d.text((x0 + 50, y0 + 30), '지금 여기', font=font('ExtraBold', 40), fill=NAVY)
    y = y0 + 100; cx = x0 + 74
    d.line((cx, y + rowh / 2, cx, y + rowh * (len(steps) - 0.5)), fill=(210, 215, 225), width=6)
    for i, t in enumerate(steps):
        cy = y + rowh / 2
        if i < now:
            d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(*TEAL, 140))
            d.line((cx - 8, cy, cx - 2, cy + 7, cx + 9, cy - 7), fill=WHITE, width=4)
            col, f = (130, 140, 155), font('SemiBold', 32)
        elif i == now:
            d.rounded_rectangle((x0 + 36, y + 4, x1 - 30, y + rowh - 4), 18, fill=(*TEAL, 40))
            d.ellipse((cx - 22, cy - 22, cx + 22, cy + 22), fill=(*TEAL, 255))
            d.text((cx - 9 if i < 9 else cx - 17, cy - 19), str(i + 1), font=font('Black', 30), fill=WHITE)
            col, f = NAVY, font('ExtraBold', 36)
        else:
            d.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), outline=(180, 188, 200), width=4, fill=WHITE)
            col, f = (95, 105, 120), font('Medium', 32)
        d.text((cx + 46, cy - 22), t, font=f, fill=col)
        y += rowh
    return True

def num_card(im, ch):
    """큰 번호 카드: 순위·실수·신호 번호 + 제목 + 요점"""
    x0, y0, x1 = 1120, BAR + 130, 1860
    d0 = ImageDraw.Draw(im)
    fn, ft, fb = font('Black', 96), font('ExtraBold', 44), font('SemiBold', 34)
    tl = wrap(d0, ch.get('ct', ch['t']), ft, x1 - x0 - 100)
    bl = [wrap(d0, b, fb, x1 - x0 - 150) for b in ch.get('b', [])]
    bl = fit_bullets(bl, y0 + 150 + len(tl) * 56 + 36, 46)
    h = 150 + len(tl) * 56 + 36 + sum(len(b) * 46 + 20 for b in bl) + 30
    d = _panel(im, x0, y0, x1, y0 + h)
    d.text((x0 + 50, y0 + 18), str(ch['num']), font=fn, fill=(*TEAL, 255))
    y = y0 + 150
    for l in tl: d.text((x0 + 54, y), l, font=ft, fill=NAVY); y += 56
    y += 10; d.line((x0 + 54, y, x0 + 170, y), fill=(*TEAL, 255), width=5); y += 30
    for b in bl:
        d.ellipse((x0 + 58, y + 16, x0 + 72, y + 30), fill=(*TEAL, 255))
        for l in b: d.text((x0 + 92, y), l, font=fb, fill=(40, 40, 50)); y += 46
        y += 20
    return True

def card(im, title, bullets):
    x0, y0, x1 = 1120, BAR + 130, 1860
    d0 = ImageDraw.Draw(im)
    ft, fb = font('ExtraBold', 50), font('SemiBold', 36)
    tl = wrap(d0, title, ft, x1 - x0 - 100)
    bl = [wrap(d0, b, fb, x1 - x0 - 150) for b in bullets]
    bl = fit_bullets(bl, y0 + 60 + len(tl) * 62 + 36)
    h = 60 + len(tl) * 62 + 36 + sum(len(b) * 48 + 20 for b in bl) + 40
    y1 = y0 + h
    s = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(s).rounded_rectangle((x0 + 8, y0 + 14, x1 + 8, y1 + 14), 30, fill=(0, 0, 0, 90))
    im.alpha_composite(s.filter(ImageFilter.GaussianBlur(16)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1, y1), 30, fill=(255, 255, 255, 232))
    d.rounded_rectangle((x0, y0, x0 + 14, y1), 7, fill=(*TEAL, 255))
    y = y0 + 50
    for l in tl:
        d.text((x0 + 54, y), l, font=ft, fill=NAVY); y += 62
    y += 10
    d.line((x0 + 54, y, x0 + 170, y), fill=(*TEAL, 255), width=5); y += 30
    for b in bl:
        d.ellipse((x0 + 58, y + 16, x0 + 72, y + 30), fill=(*TEAL, 255))
        for l in b:
            d.text((x0 + 92, y), l, font=fb, fill=(40, 40, 50)); y += 48
        y += 20

CARD_LIMIT = H - BAR - 200  # 카드 아래끝 한계(자막 위). build 에서 대사마다 갱신

def subtitle_top(text):
    d = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    n = len(wrap(d, text, font('Bold', 44), 1500))
    return H - BAR - 26 - (n * 60 + 34) - 26

def fit_bullets(bl, y_start, per_line=48, gap=20):
    """카드가 자막과 겹치지 않도록 들어가는 요점만 남김"""
    out, y = [], y_start
    for b in bl:
        hh = len(b) * per_line + gap
        if y + hh > CARD_LIMIT - 40: break
        out.append(b); y += hh
    return out

def subtitle(im, spk, text):
    d = ImageDraw.Draw(im)
    f = font('Bold', 44)
    lines = wrap(d, text, f, 1500)
    lh = 60
    bh = len(lines) * lh + 34
    y1 = H - BAR - 26; y0 = y1 - bh
    d.rounded_rectangle((150, y0, W - 150, y1), 22, fill=(8, 14, 26, 205))
    s = SPK[spk]
    fn = font('ExtraBold', 30)
    nw = d.textlength(s['name'], font=fn)
    if spk != 'V':  # 다큐 내레이션은 이름표 없이
        d.rounded_rectangle((180, y0 - 26, 180 + nw + 40, y0 + 20), 18, fill=(*s['color'], 255))
        d.text((200, y0 - 20), s['name'], font=fn, fill=WHITE)
    y = y0 + 20
    for l in lines:
        w = d.textlength(l, font=f)
        d.text(((W - w) / 2, y), l, font=f, fill=WHITE); y += lh

def centered(d, t, f, y, fill=WHITE):
    w = d.textlength(t, font=f); d.text(((W - w) / 2, y), t, font=f, fill=fill)

def title_overlay(v):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    g = Image.new('RGBA', (W, H), (0, 0, 0, 0)); gd = ImageDraw.Draw(g)
    for y in range(H):
        gd.line((0, y, W, y), fill=(5, 10, 20, int(60 + 150 * (y / H))))
    im.alpha_composite(g)
    d = ImageDraw.Draw(im); letterbox(d); badge(d)
    centered(d, '안산 성민의원  ·  ' + FMT[0], font('Bold', 40), 300, MINT)
    y = 380
    for l in wrap(d, v['title'], font('Black', 88), 1600):
        centered(d, l, font('Black', 88), y); y += 108
    y += 20
    for l in wrap(d, v['sub'], font('SemiBold', 44), 1500):
        centered(d, l, font('SemiBold', 44), y, (225, 235, 245)); y += 60
    return im

def chapter_overlay(no, t, bullets):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 120))
    d = ImageDraw.Draw(im); letterbox(d); badge(d)
    centered(d, f'{FMT[2]} {no}', font('Bold', 44), 370, MINT)
    centered(d, t, font('Black', 84), 440)
    d.line((W / 2 - 80, 560, W / 2 + 80, 560), fill=MINT, width=6)
    y = 600
    for b in bullets[:3]:
        centered(d, '· ' + b, font('Medium', 38), y, (220, 232, 245)); y += 54
    return im

def outro_overlay():
    im = Image.new('RGBA', (W, H), (*NAVY, 225))
    d = ImageDraw.Draw(im); letterbox(d)
    centered(d, '안산 성민의원', font('Black', 80), 280)
    centered(d, '경기도 안산시 단원구 중앙대로 457, 2~4층 (안산역 앞)', font('SemiBold', 42), 410, (220, 235, 250))
    centered(d, '전화 031-493-7572', font('SemiBold', 42), 476, (220, 235, 250))
    centered(d, '구독하시면 다음 검진 이야기도 받아보실 수 있습니다', font('SemiBold', 42), 580, MINT)
    f3 = font('Regular', 32)
    centered(d, '일반적인 건강 정보이며 개인의 진단이나 치료를 대신하지 않습니다.', f3, 806, (190, 205, 225))
    return im

def thumbnail_doc(v, path):
    im = make_doc_bg(1.2, 0.5, 0.5, 7).resize((1280, 720), Image.LANCZOS).convert('RGBA')
    d = ImageDraw.Draw(im)
    g = Image.new('RGBA', (1280, 720), (0, 0, 0, 0)); gd = ImageDraw.Draw(g)
    for y in range(720): gd.line((0, y, 1280, y), fill=(0, 0, 0, int(80 + y / 720 * 140)))
    im.alpha_composite(g); d = ImageDraw.Draw(im)
    if v.get('thumb_year'):
        d.text((50, 40), v['thumb_year'], font=font('Black', 150), fill=(*TEAL, 255))
    f = font('Black', 80)
    lines = wrap(d, v.get('thumb') or v['title'], f, 1180)[:3]
    y = 690 - len(lines) * 96
    for i, l in enumerate(lines):
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
            d.text((50 + dx, y + dy), l, font=f, fill=(0, 0, 0))
        d.text((50, y), l, font=f, fill=(255, 235, 90) if i == len(lines) - 1 else WHITE); y += 96
    im.convert('RGB').save(path, quality=90)

def thumbnail(v, path):
    if v.get('format') == 'doc': return thumbnail_doc(v, path)
    bg = make_bg(SPK['N']['img'], 1.0).resize((1280, 720), Image.LANCZOS).convert('RGBA')
    dc = make_bg(SPK['D']['img'], 1.25, 0.33, 0.35).resize((1280, 720), Image.LANCZOS).convert('RGBA')
    im = Image.new('RGBA', (1280, 720))
    im.alpha_composite(dc.crop((0, 0, 640, 720)), (0, 0))
    im.alpha_composite(bg.crop((0, 0, 640, 720)), (640, 0))
    d = ImageDraw.Draw(im)
    g = Image.new('RGBA', (1280, 720), (0, 0, 0, 0)); gd = ImageDraw.Draw(g)
    for y in range(720): gd.line((0, y, 1280, y), fill=(0, 0, 0, int(max(0, (y - 260)) / 460 * 230)))
    im.alpha_composite(g); d = ImageDraw.Draw(im)
    t = v.get('thumb') or v['title']
    f = font('Black', 78)
    lines = wrap(d, t, f, 1180)[:2]
    y = 690 - len(lines) * 92
    for l in lines:
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
            d.text((50 + dx, y + dy), l, font=f, fill=(0, 0, 0))
        d.text((50, y), l, font=f, fill=(255, 235, 90)); y += 92
    fl = font('Bold', 32); lw = d.textlength(FMT[0], font=fl)
    d.rounded_rectangle((1240 - lw - 44, 30, 1240, 84), 26, fill=(*TEAL, 235))
    d.text((1240 - lw - 22, 38), FMT[0], font=fl, fill=WHITE)
    im.convert('RGB').save(path, quality=90)

# ---------- 음악 ----------
def music(path, total):
    sr = 22050; n = int(total * sr); out = np.zeros(n, dtype=np.float32)
    chords = [[220.0, 261.63, 329.63], [174.61, 220.0, 261.63], [196.0, 246.94, 293.66], [164.81, 207.65, 246.94]]
    seg = 6.0
    for i in range(int(total / seg) + 1):
        s, e = int(i * seg * sr), min(n, int((i + 1) * seg * sr + sr))
        if s >= n: break
        tt = np.arange(e - s) / sr
        env = np.minimum(1, tt / 2) * np.minimum(1, np.maximum(0, seg + 1 - tt) / 2)
        for fq in chords[i % 4]:
            out[s:e] += (env * (np.sin(2 * np.pi * fq * tt) + 0.25 * np.sin(2 * np.pi * fq * 0.5 * tt)) / 6).astype(np.float32)
    t = np.arange(n) / sr
    out *= np.minimum(1, np.minimum(t / 3, (total - t) / 4)).astype(np.float32)
    out = out / (np.abs(out).max() + 1e-9) * 0.9
    with wave.open(path, 'w') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((out * 32767).astype(np.int16).tobytes())

# ---------- 조립 ----------
def build(v, out, wd):
    global CARD_LIMIT
    os.makedirs(wd, exist_ok=True)
    set_format(v); set_cast(v)
    # 1) 대사 목록
    items = []  # (kind, chapter_idx, spk, text, mp3)
    k = 0
    for ci, ch in enumerate(v['chapters']):
        items.append(('chapter', ci, None, None, None))
        for spk, text in ch['lines']:
            items.append(('line', ci, spk, text, f'{wd}/a{k:04d}.mp3')); k += 1
    asyncio.run(tts_all([(t, s, m) for kind, _, s, t, m in items if kind == 'line']))
    print('tts done', k, flush=True)

    # 2) 배경 이미지(카메라 컷): 화자별 와이드/클로즈업
    bgs = {
        'city': make_bg('city.png', 1.0, dark=0.15),
        'city_blur': make_bg('city.png', 1.1, blur=6, dark=0.35),
        'D0': make_bg(SPK['D']['img'], 1.0, 0.5, 0.40), 'D1': make_bg(SPK['D']['img'], 1.3, 0.32, 0.28),
        'N0': make_bg(SPK['N']['img'], 1.0, 0.5, 0.40), 'N1': make_bg(SPK['N']['img'], 1.3, 0.30, 0.28),
        'V0': make_doc_bg(1.0, 0.5, 0.5, 1), 'V1': make_doc_bg(1.45, 0.3, 0.45, 2),
        'P0': make_bg('city.png', 1.2, 0.5, 0.5, blur=2, dark=0.25), 'P1': make_bg('city.png', 1.5, 0.35, 0.45, blur=3, dark=0.3),
    }
    for kname, im in bgs.items(): im.save(f'{wd}/bg_{kname}.png')
    # 배경 클립(64초): 진행자 움직임 영상(assets/이름.mp4)이 있으면 그것을, 없으면 정지 사진을 씀
    # 진행자 카메라: assets/faces.json 의 얼굴 위치로 화면을 잡아 얼굴이 레터박스·카드에 가리지 않게 함
    faces = json.load(open(os.path.join(A, 'faces.json'))) if os.path.exists(os.path.join(A, 'faces.json')) else {}
    # N0(간호사 와이드)은 얼굴 크기를 키우지 않아 전신(사진 전체)이 보이게 함 (원장님 지시 12-15)
    cams = {'D0': (SPK['D']['img'], 0.24), 'D1': (SPK['D']['img'], 0.27),
            'N0': (SPK['N']['img'], 0.0), 'N1': (SPK['N']['img'], 0.27)}
    enc = f'-c:v libx264 -preset veryfast -crf 20 -r {FPS} -g 12 -pix_fmt yuv420p -an'
    for kname in bgs:
        clip = f'{wd}/bgc_{kname}.mp4'
        cam = cams.get(kname)
        if not cam:
            sh(f"ffmpeg -y -loglevel error -loop 1 -framerate {FPS} -i {wd}/bg_{kname}.png -t 64 {enc} -tune stillimage {clip}")
            continue
        img, fh_t = cam; stem = os.path.splitext(img)[0]
        mv = os.path.join(A, stem + '.mp4'); is_v = os.path.exists(mv)
        srcf = mv if is_v else os.path.join(A, img)
        f = (faces.get(stem) or {}).get('mp4' if is_v else 'png') or [0.33, 0.28, 0.3]
        vw, vh = [int(x) for x in subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', srcf]).decode().strip().split(',')[:2]]
        sc = max(fh_t * BGH / (f[2] * vh), BGW / vw, BGH / vh)   # 얼굴 크기 맞추고 화면을 덮게
        sw, shh = int(vw * sc) // 2 * 2, int(vh * sc) // 2 * 2
        ox = int(min(0, max(BGW - sw, 0.33 * BGW - f[0] * sw)))  # 얼굴을 왼쪽 1/3 (오른쪽은 카드 자리)
        oy = int(min((0.27 if fh_t == 0 else 0.36) * BGH - f[1] * shh, BGH * 0.45))  # 얼굴 중심 높이(전신 컷은 더 위로)
        # 사진이 항상 화면 맨 위까지 덮게 함: 위쪽에 흐린 반투명 띠가 생기지 않게 (원장님 지시 12-15)
        oy = int(min(0, max(oy, BGH - shh)))
        inp = (f"-i '{mv}'" if is_v else f"-loop 1 -framerate {FPS} -i '{srcf}'")
        pp = (f"[0:v]fps={FPS},split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1[s0];" if is_v else f"[0:v]fps={FPS},trim=duration=8[s0];")
        flt = (pp + f"[s0]split[f][g];[g]crop=iw*0.35:ih*0.5:iw*0.63:0,scale={BGW}:{BGH},boxblur=30:3,eq=brightness=-0.05[bk];"
               f"[f]scale={sw}:{shh}:flags=lanczos[fg];[bk][fg]overlay={ox}:{oy},eq=contrast=1.08:saturation=0.92,vignette=PI/5,setsar=1[o]")
        sh(f"ffmpeg -y -loglevel error {inp} -filter_complex \"{flt}\" -map '[o]' -t 16 {enc} {wd}/pp_{kname}.mp4")
        sh(f"ffmpeg -y -loglevel error -stream_loop 4 -i {wd}/pp_{kname}.mp4 -t 64 -c copy {clip}")
    rng = random.Random(v['id'])
    entries = []
    def add(bgname, ovpng, d):
        entries.append((bgname, ovpng, d))

    INTRO, CH, OUTRO = 8.0, 6.0, 10.0
    title_overlay(v).save(f'{wd}/o_title.png'); add('city', 'o_title.png', INTRO)
    audio = [('sil', INTRO)]
    last_spk, shot = None, 0
    t_now = INTRO; ch_times = []
    ls_jobs = []  # 립싱크할 핵심 장면 (entries 번호, 카메라, 길이)
    lc = 0  # 챕터 안 대사 순번
    for idx, (kind, ci, spk, text, mp) in enumerate(items):
        ch = v['chapters'][ci]
        if kind == 'chapter':
            chapter_overlay(ci + 1, ch['t'], ch.get('b', [])).save(f'{wd}/o_ch{ci:02d}.png')
            ch_times.append((t_now, ch['t'])); t_now += CH
            add('city_blur', f'o_ch{ci:02d}.png', CH); audio.append(('sil', CH)); lc = 0; continue
        d = dur(mp) + GAP
        if spk != last_spk: shot = 0
        else: shot = (shot + 1) % 4
        cam = f"{spk}{1 if shot in (1, 2) else 0}"
        last_spk = spk
        im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im); letterbox(dr); badge(dr); chapter_tag(dr, ci + 1, ch['t'])
        CARD_LIMIT = subtitle_top(text)
        if not card_extra(im, ch): card(im, ch.get('ct', ch['t']), ch.get('b', []))
        subtitle(im, spk, text)
        name = f'o{idx:04d}.png'; im.save(f'{wd}/{name}', compress_level=1)
        if spk in ('D', 'N') and d <= 30:
            key = lc < 2 or (ci == 0 and lc < 4)  # 챕터 첫 대사 = 핵심 장면
            if key or LS_ALL: ls_jobs.append((len(entries), cam, d, 0 if key else 1))
        lc += 1
        add(cam, name, d); audio.append((mp, d)); t_now += d
    outro_overlay().save(f'{wd}/o_out.png'); add('city_blur', 'o_out.png', OUTRO); audio.append(('sil', OUTRO))
    total = sum(d for _, d in audio)

    # 3) 음성 트랙 (정확한 길이로 패딩)
    parts = []
    for i, (src, d) in enumerate(audio):
        p = f'{wd}/w{i:04d}.wav'
        if src == 'sil':
            sh(f'ffmpeg -y -loglevel error -f lavfi -i anullsrc=r=24000:cl=mono -t {d:.3f} {p}')
        else:
            sh(f'ffmpeg -y -loglevel error -i {src} -af apad -t {d:.3f} -ar 24000 -ac 1 {p}')
        parts.append(f"file 'w{i:04d}.wav'")
    open(f'{wd}/al.txt', 'w').write('\n'.join(parts) + '\n')
    sh(f'ffmpeg -y -loglevel error -f concat -safe 0 -i {wd}/al.txt -c pcm_s16le {wd}/voice.wav')
    music(f'{wd}/music.wav', total)

    # 3-2) 핵심 장면 립싱크: 얼굴이 크게 나오는 인트로·챕터 첫 대사만 입모양을 실제 발음에 맞춤
    # 핵심 장면 먼저, 그다음 나머지 대사(앞에서부터). 편당 상한 LIPSYNC_SEC_PER_VIDEO
    ls_jobs = [j[:3] for j in sorted(ls_jobs, key=lambda j: (j[3], j[0]))]
    if LS_PER_VIDEO > 0:
        cap, keep = LS_PER_VIDEO, []
        for j in ls_jobs:
            if j[2] <= cap: keep.append(j); cap -= j[2]
        ls_jobs = keep
    ls_jobs = sorted(lipsync.within_budget(ls_jobs), key=lambda j: j[0]) if lipsync.enabled() else []
    if ls_jobs:
        lrng = random.Random(v['id'] + '-ls'); jobs = []
        for ei, cam, d in ls_jobs:
            ip = lrng.randrange(0, int((63.5 - d) * 2)) / 2
            src = f'{wd}/lss_{ei:04d}.mp4'
            sh(f"ffmpeg -y -loglevel error -ss {ip:.3f} -i {wd}/bgc_{cam}.mp4 -t {d:.3f} -c:v libx264 -preset veryfast -crf 18 -an {src}")
            jobs.append((src, f'{wd}/w{ei:04d}.wav', f'{wd}/ls_{ei:04d}.mp4', d, BGW, BGH, FPS))
        res = lipsync.run(jobs)
        ok = 0
        for (ei, cam, d), r in zip(ls_jobs, res):
            if r:
                bn, ov, dd = entries[ei]; entries[ei] = (f'LS{ei:04d}', ov, dd); ok += 1
        lipsync.record(sum(d for (_, _, d), r in zip(ls_jobs, res) if r))
        print(f'lipsync {ok}/{len(ls_jobs)} 장면, {sum(d for _, _, d in ls_jobs):.0f}초', flush=True)

    # 4) 합성: 약 2분 단위 조각으로 나눠 렌더(클라우드에서 긴 작업이 끊기지 않게) -> 이어붙이기
    chunks, cur, acc = [], [], 0.0
    for e in entries:
        if e[0].startswith('LS'):  # 립싱크 장면은 따로 한 조각으로 렌더(이어붙이기 타이밍 문제 방지)
            if cur: chunks.append(cur); cur, acc = [], 0.0
            chunks.append([e]); continue
        cur.append(e); acc += e[2]
        if acc >= 120: chunks.append(cur); cur, acc = [], 0.0
    if cur: chunks.append(cur)
    preset = os.environ.get('X264_PRESET', 'veryfast')
    t0 = 0.0; parts = []
    for ci, ch in enumerate(chunks):
        t1 = t0 + sum(e[2] for e in ch)
        nfr = round(t1 * FPS) - round(t0 * FPS)
        bgl, ovl = [], []
        for bgname, ovpng, d in ch:
            left = d
            if bgname.startswith('LS'):
                bgl += [f"file 'ls_{bgname[2:]}.mp4'", 'inpoint 0', f'outpoint {d:.3f}']; left = 0
            while left > 1e-6:
                seg = min(left, 60.0)
                ip = rng.randrange(0, int((63.5 - seg) * 2)) / 2 if seg < 63 else 0
                bgl += [f"file 'bgc_{bgname}.mp4'", f'inpoint {ip:.3f}', f'outpoint {ip + seg:.3f}']
                left -= seg
            ovl += [f"file '{ovpng}'", f'duration {d:.3f}']
        ovl += ovl[-2:-1]
        open(f'{wd}/bg{ci:02d}.txt', 'w').write('\n'.join(bgl) + '\n')
        open(f'{wd}/ov{ci:02d}.txt', 'w').write('\n'.join(ovl) + '\n')
        flt = (f"[0:v]fps={FPS},crop={W}:{H}:x='96+90*sin((t+{t0:.3f})/11)':y='12+10*sin((t+{t0:.3f})/7)',setsar=1[b];"
               f"[1:v]fps={FPS},format=rgba[o];[b][o]overlay=0:0:format=auto,format=yuv420p[vv]")
        part = f'{wd}/part{ci:02d}.mp4'
        if len(ch) == 1 and ch[0][0].startswith('LS'):
            src_in = f"-i {wd}/ls_{ch[0][0][2:]}.mp4 -loop 1 -framerate {FPS} -i {wd}/{ch[0][1]}"
        else:
            src_in = f"-f concat -safe 0 -i {wd}/bg{ci:02d}.txt -f concat -safe 0 -i {wd}/ov{ci:02d}.txt"
        sh(f"ffmpeg -y -loglevel error {src_in} "
           f"-filter_complex \"{flt}\" -map '[vv]' -frames:v {nfr} -c:v libx264 -preset {preset} -crf 23 -r {FPS} -g {FPS * 4} '{part}'")
        parts.append(f"file '{part}'")
        print(f'video {ci + 1}/{len(chunks)}', flush=True)
        t0 = t1
    open(f'{wd}/parts.txt', 'w').write('\n'.join(parts) + '\n')
    afl = "[1:a]loudnorm=I=-16:TP=-1.5[va];[2:a]volume=0.06[ma];[va][ma]amix=inputs=2:duration=first:normalize=0,apad[aa]"
    sh(f"ffmpeg -y -loglevel error -f concat -safe 0 -i {wd}/parts.txt -i {wd}/voice.wav -i {wd}/music.wav "
       f"-filter_complex \"{afl}\" -map 0:v -map '[aa]' -c:v copy -c:a aac -b:a 128k -t {total:.2f} -movflags +faststart '{out}'")
    thumbnail(v, os.path.splitext(out)[0] + '.jpg')
    print('done', round(total / 60, 1), 'min ->', out, flush=True)
    lines = ['0:00 시작'] + [f'{int(t // 60)}:{int(t % 60):02d} {name}' for t, name in ch_times]
    return total, '\n'.join(lines)

if __name__ == '__main__':
    v = json.load(open(sys.argv[1], encoding='utf-8'))
    out = sys.argv[2]
    wd = sys.argv[3] if len(sys.argv) > 3 else '/tmp/work_' + v['id']
    build(v, out, wd)
