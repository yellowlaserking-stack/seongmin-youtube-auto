"""핵심 장면 립싱크 (fal.ai).

FAL_KEY 환경변수가 있을 때만 동작한다. 없거나 실패하면 None 을 돌려주고,
render.py 는 원래의 움직이는 배경을 그대로 쓴다.
"""
import os, subprocess
from concurrent.futures import ThreadPoolExecutor

MODEL = os.environ.get('LIPSYNC_MODEL', 'fal-ai/sync-lipsync/v2/pro')
WORKERS = int(os.environ.get('LIPSYNC_WORKERS', '6'))


def enabled():
    return bool(os.environ.get('FAL_KEY'))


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
    with ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(_one, jobs))
