"""핵심 장면 립싱크 (fal.ai).

FAL_KEY 환경변수가 있을 때만 동작한다. 없거나 실패하면 None 을 돌려주고,
render.py 는 원래의 움직이는 배경을 그대로 쓴다.
"""
import os, json, subprocess, datetime
from concurrent.futures import ThreadPoolExecutor

MODEL = os.environ.get('LIPSYNC_MODEL', 'fal-ai/sync-lipsync/v2/pro')
WORKERS = int(os.environ.get('LIPSYNC_WORKERS', '6'))


# 하루 립싱크 총 길이(초) 상한. 월 예산에 맞춰 조절 (기본 30초 ≈ 하루 인트로 1편)
SEC_PER_DAY = float(os.environ.get('LIPSYNC_SEC_PER_DAY', '360'))
# 한 달 상한(초). 월 1,000달러 예산 기준(분당 약 5달러 가정) 3시간 = 약 900달러
SEC_PER_MONTH = float(os.environ.get('LIPSYNC_SEC_PER_MONTH', '10800'))
USAGE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'lipsync_usage')
# 실행마다 따로 파일을 남겨(날짜_시각.txt, 내용=초) 동시에 돈 작업끼리 충돌하지 않게 함


def _today():
    return (datetime.datetime.utcnow() + datetime.timedelta(hours=9)).strftime('%Y-%m-%d')


def used_today(prefix=None):
    t = prefix or _today(); tot = 0.0
    if os.path.isdir(USAGE_DIR):
        for f in os.listdir(USAGE_DIR):
            if f.startswith(t):
                try: tot += float(open(os.path.join(USAGE_DIR, f)).read().strip() or 0)
                except Exception: pass
    return tot


def within_budget(jobs):
    """오늘 남은 예산 안에 드는 장면만 앞에서부터 고름. (무료 로컬은 제한 없음)"""
    if LOCAL: return list(jobs)
    left = min(SEC_PER_DAY - used_today(), SEC_PER_MONTH - used_today(_today()[:7]))
    out = []
    for j in jobs:
        if j[2] <= left: out.append(j); left -= j[2]
        else: break
    return out


def record(sec):
    if sec <= 0 or LOCAL: return
    os.makedirs(USAGE_DIR, exist_ok=True)
    now = datetime.datetime.utcnow() + datetime.timedelta(hours=9)
    name = f"{now:%Y-%m-%d_%H%M%S}_{os.environ.get('GITHUB_RUN_ID', os.getpid())}.txt"
    open(os.path.join(USAGE_DIR, name), 'w').write(f'{sec:.1f}\n')


LOCAL = os.environ.get('LIPSYNC_LOCAL') == '1'  # 무료 Wav2Lip(CPU). 결제 없음


def enabled():
    if LOCAL:
        import w2l
        return w2l.available()
    # 원장님 지시(12-15): 유료 립싱크 완전 중단. LIPSYNC_ON=1 을 직접 넣지 않는 한 절대 호출 안 함
    return os.environ.get('LIPSYNC_ON') == '1' and bool(os.environ.get('FAL_KEY'))


def _one(job):
    """job = (src_clip, audio_wav, out_mp4, dur, w, h, fps). 성공하면 out_mp4."""
    src, wav, out, d, w, h, fps = job
    try:
        import fal_client, requests
        vurl = fal_client.upload_file(src)
        aurl = fal_client.upload_file(wav)
        args = {'video_url': vurl, 'audio_url': aurl}
        if 'sync-lipsync' in MODEL:
            args['sync_mode'] = 'cut_off'
        res = fal_client.subscribe(MODEL, arguments=args)
        url = (res.get('video') or {}).get('url')
        if not url:
            print('lipsync: 결과 없음', res, flush=True); return None
        raw = out + '.raw.mp4'
        with requests.get(url, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(raw, 'wb') as f:
                for c in r.iter_content(1 << 20): f.write(c)
        # 원래 배경 클립과 같은 크기·프레임으로 맞추고, 짧으면 마지막 장면을 늘려 길이를 채움
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', raw, '-vf',
                        f'scale={w}:{h}:flags=lanczos,fps={fps},tpad=stop_mode=clone:stop_duration=5,setsar=1',
                        '-t', f'{d:.3f}', '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18',
                        '-r', str(fps), '-g', '12', '-pix_fmt', 'yuv420p', out], check=True)
        os.remove(raw)
        return out
    except Exception as e:  # 한 장면이 실패해도 영상 전체는 계속
        print('lipsync 실패:', type(e).__name__, str(e)[:300], flush=True)
        return None


def run(jobs):
    """jobs 목록을 병렬로 처리. 결과는 jobs 순서대로 out 경로 또는 None."""
    if not jobs: return []
    if LOCAL:  # 모델 한 번만 올려 차례로 처리 (CPU)
        import w2l, time
        res, t0 = [], time.time()
        for k, (src, wav, out, d, w, h, fps) in enumerate(jobs):
            raw = out + '.w2l.mp4'
            r = w2l.sync(src, wav, raw, d, fps)
            if r:
                subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', raw, '-vf',
                                f'scale={w}:{h}:flags=lanczos,fps={fps},tpad=stop_mode=clone:stop_duration=5,setsar=1',
                                '-t', f'{d:.3f}', '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18',
                                '-r', str(fps), '-g', '12', '-pix_fmt', 'yuv420p', out], check=True)
                os.remove(raw); res.append(out)
            else: res.append(None)
            if k % 20 == 0: print(f'w2l {k + 1}/{len(jobs)} ({time.time() - t0:.0f}s)', flush=True)
        return res
    with ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(_one, jobs))
