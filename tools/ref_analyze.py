"""참고 영상 분석 (원장님이 보내신 영상 형식·목소리 참고용).
메타데이터·자막·화면 캡처·목소리 비슷한 무료 TTS 순위. 결과는 /tmp/out (아티팩트 1일 보관, 저장소엔 안 올림)"""
import os, re, json, subprocess, glob, asyncio, traceback
import numpy as np
OUT = '/tmp/out'; os.makedirs(OUT + '/frames', exist_ok=True); os.makedirs('/tmp/cand', exist_ok=True)
URL = os.environ['REF_URL']
def sh(c):
    print('+', c, flush=True); return subprocess.run(c, shell=True)

sh(f'yt-dlp --skip-download --dump-json "{URL}" > /tmp/meta.json')
try:
    m = json.load(open('/tmp/meta.json'))
    keep = {k: m.get(k) for k in ['title', 'channel', 'duration', 'view_count', 'like_count', 'upload_date',
                                  'description', 'chapters', 'tags', 'channel_follower_count']}
    json.dump(keep, open(OUT + '/meta.json', 'w'), ensure_ascii=False, indent=1)
except Exception: traceback.print_exc()

sh(f'yt-dlp --skip-download --write-auto-subs --write-subs --sub-langs "ko.*,ko" --sub-format vtt -o "/tmp/sub" "{URL}"')
for f in glob.glob('/tmp/sub*.vtt'):
    lines, prev = [], None
    for l in open(f, encoding='utf-8'):
        l = l.strip()
        if not l or '-->' in l or l.startswith(('WEBVTT', 'Kind:', 'Language:')): continue
        l = re.sub(r'<[^>]+>', '', l)
        if l != prev: lines.append(l); prev = l
    open(OUT + '/transcript_' + os.path.basename(f) + '.txt', 'w').write('\n'.join(lines))

sh(f'yt-dlp -f "bv*[height<=480]+ba/b[height<=480]" --merge-output-format mp4 -o /tmp/ref.mp4 "{URL}"')
if os.path.exists('/tmp/ref.mp4'):
    d = float(subprocess.check_output('ffprobe -v error -show_entries format=duration -of csv=p=0 /tmp/ref.mp4', shell=True))
    for i in range(24):
        t = d * (i + 0.5) / 24
        sh(f'ffmpeg -loglevel error -y -ss {t:.1f} -i /tmp/ref.mp4 -frames:v 1 -vf scale=640:-2 -q:v 4 {OUT}/frames/f{i:02d}_{int(t)}s.jpg')
    sh('ffmpeg -loglevel error -y -ss 60 -t 120 -i /tmp/ref.mp4 -ac 1 -ar 16000 /tmp/ref.wav')

# 후보: 무료 edge 한국어 + 다국어 목소리
TEXT = '천육백년대, 스페인의 은화는 바다를 건너 전 세계로 퍼져 나갔습니다. 그리고 그 흐름은, 오늘 우리의 건강검진 결과지에도 놀라울 만큼 비슷한 교훈을 남깁니다.'
import edge_tts
async def edge():
    vs = await edge_tts.list_voices()
    names = [v['ShortName'] for v in vs if v['Locale'].startswith('ko-') or 'Multilingual' in v['ShortName']]
    for n in names:
        for k in range(3):
            try:
                await edge_tts.Communicate(TEXT, n).save(f'/tmp/cand/edge__{n}.mp3'); break
            except Exception as e:
                print('edge fail', n, e); await asyncio.sleep(3)
asyncio.run(edge())

import librosa
from resemblyzer import VoiceEncoder, preprocess_wav
enc = VoiceEncoder()
def emb(p):
    w, _ = librosa.load(p, sr=16000); return enc.embed_utterance(preprocess_wav(w, 16000)), w
def f0(w):
    f, _, _ = librosa.pyin(w[:16000 * 30], fmin=60, fmax=400, sr=16000); f = f[~np.isnan(f)]
    return float(np.median(f)) if len(f) else 0
res = {}
if os.path.exists('/tmp/ref.wav'):
    r, rw = emb('/tmp/ref.wav'); res['ref_f0'] = f0(rw); rows = []
    for p in sorted(glob.glob('/tmp/cand/*.mp3')):
        try:
            e, w = emb(p); rows.append((float(np.dot(r, e)), os.path.basename(p)[:-4], f0(w)))
        except Exception as ex: print('emb fail', p, ex)
    rows.sort(reverse=True); res['ranking'] = rows
    for s, n, _ in rows[:6]: sh(f'cp "/tmp/cand/{n}.mp3" {OUT}/top_{n}.mp3')
json.dump(res, open(OUT + '/voice_match.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False)[:3000])
