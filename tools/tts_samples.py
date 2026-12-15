"""한국어 원어민 고급 목소리 샘플 (fal.ai MiniMax). 결과: samples/tts/*.mp3"""
import os, requests, fal_client, traceback
TEXT = os.environ.get('SAMPLE_TEXT') or '안녕하세요, 안산 성민의원입니다. 오늘은 건강검진 결과지에서 꼭 확인해야 할 수치 세 가지를, 쉽고 편하게 알려드릴게요.'
VOICES = [
    ('남1_차분한신사', 'Korean_CalmGentleman'), ('남2_지적인남성', 'Korean_IntellectualMan'),
    ('남3_믿음직한청년', 'Korean_ReliableYouth'), ('남4_지혜로운선생님', 'Korean_WiseTeacher'),
    ('여1_차분한여성', 'Korean_CalmLady'), ('여2_사려깊은여성', 'Korean_ThoughtfulWoman'),
    ('여3_다정한여성', 'Korean_GentleWoman'), ('여4_친근한언니', 'Korean_FriendlyBigSister'),
]
MODELS = ['fal-ai/minimax/speech-02-hd', 'fal-ai/minimax/preview/speech-2.5-hd']
os.makedirs('samples/tts', exist_ok=True)
for name, vid in VOICES:
    for m in MODELS:
        try:
            r = fal_client.subscribe(m, arguments={'text': TEXT, 'language_boost': 'Korean', 'output_format': 'url',
                                                   'voice_setting': {'voice_id': vid, 'speed': 1.0, 'vol': 1.0, 'pitch': 0}})
            url = (r.get('audio') or {}).get('url')
            open(f'samples/tts/{name}.mp3', 'wb').write(requests.get(url, timeout=120).content)
            print('OK', name, vid, m, flush=True); break
        except Exception as e:
            print('FAIL', name, vid, m, type(e).__name__, str(e)[:300], flush=True)
