"""립싱크 모델 품질·비용 비교 샘플 (같은 영상·같은 음성). 결과: samples/lipsync_cmp/*.mp4"""
import os, time, requests, fal_client
V = fal_client.upload_file('samples/lipsync_src.mp4'); A = fal_client.upload_file('samples/lipsync_voice.mp3')
MODELS = [
    ('1_sync2pro_분당5달러', 'fal-ai/sync-lipsync/v2/pro', {'sync_mode': 'cut_off'}),
    ('2_sync2_분당3달러', 'fal-ai/sync-lipsync/v2', {'sync_mode': 'cut_off'}),
    ('3_veed_분당0.4달러', 'veed/lipsync', {}),
    ('4_latentsync_분당0.3달러', 'fal-ai/latentsync', {}),
]
os.makedirs('samples/lipsync_cmp', exist_ok=True)
for name, m, extra in MODELS:
    t = time.time()
    try:
        r = fal_client.subscribe(m, arguments={'video_url': V, 'audio_url': A, **extra})
        url = (r.get('video') or {}).get('url')
        open(f'samples/lipsync_cmp/{name}.mp4', 'wb').write(requests.get(url, timeout=300).content)
        print('OK', name, f'{time.time()-t:.0f}s', flush=True)
    except Exception as e:
        print('FAIL', name, type(e).__name__, str(e)[:300], flush=True)
