"""한국어 원어민 고급 목소리 샘플 (fal.ai MiniMax). 결과: samples/tts/*.mp3"""
import os, requests, fal_client, traceback
TEXT = os.environ.get('SAMPLE_TEXT') or '안녕하세요, 안산 성민의원입니다. 오늘은 건강검진 결과지에서 꼭 확인해야 할 수치 세 가지를, 쉽고 편하게 알려드릴게요.'
VOICES_YOUNG = [
    ('젊은남1_다정한남친', 'Korean_CheerfulBoyfriend'), ('젊은남2_용감한청년', 'Korean_BraveYouth'),
    ('젊은남3_긍정청년', 'Korean_OptimisticYouth'), ('젊은남4_쿨한후배', 'Korean_CheerfulCoolJunior'),
    ('젊은남5_차가운청년', 'Korean_ColdYoungMan'), ('젊은남6_운동하는학생', 'Korean_AthleticStudent'),
    ('젊은여1_상냥한여성', 'Korean_SweetGirl'), ('젊은여2_매력적인언니', 'Korean_CharmingSister'),
    ('젊은여3_매혹적인언니', 'Korean_EnchantingSister'), ('젊은여4_밝은여동생', 'Korean_CheerfulLittleSister'),
    ('젊은여5_믿음직한언니', 'Korean_ReliableSister'), ('젊은여6_소꿉친구', 'Korean_ChildhoodFriendGirl'),
]
VOICES = [
    ('남1_차분한신사', 'Korean_CalmGentleman'), ('남2_지적인남성', 'Korean_IntellectualMan'),
    ('남3_믿음직한청년', 'Korean_ReliableYouth'), ('남4_지혜로운선생님', 'Korean_WiseTeacher'),
    ('여1_차분한여성', 'Korean_CalmLady'), ('여2_사려깊은여성', 'Korean_ThoughtfulWoman'),
    ('여3_다정한여성', 'Korean_GentleWoman'), ('여4_친근한언니', 'Korean_FriendlyBigSister'),
]
MODELS = ['fal-ai/minimax/speech-02-hd', 'fal-ai/minimax/preview/speech-2.5-hd']
OUT = 'samples/tts_young' if os.environ.get('SET') == 'young' else 'samples/tts'
if OUT.endswith('young'): VOICES = VOICES_YOUNG
os.makedirs(OUT, exist_ok=True)
for name, vid in VOICES:
    for m in MODELS:
        try:
            r = fal_client.subscribe(m, arguments={'text': TEXT, 'language_boost': 'Korean', 'output_format': 'url',
                                                   'voice_setting': {'voice_id': vid, 'speed': 1.0, 'vol': 1.0, 'pitch': 0}})
            url = (r.get('audio') or {}).get('url')
            open(f'{OUT}/{name}.mp3', 'wb').write(requests.get(url, timeout=120).content)
            print('OK', name, vid, m, flush=True); break
        except Exception as e:
            print('FAIL', name, vid, m, type(e).__name__, str(e)[:300], flush=True)
