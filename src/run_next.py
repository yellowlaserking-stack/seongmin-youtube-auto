"""다음 영상 1편 처리.

UPLOAD_MODE=hold : (API 감사 통과 전) 영상을 만들어 GitHub Release 에 보관만 함 -> held/
UPLOAD_MODE=api  : 보관해 둔 영상(held/)부터 먼저 올리고, 없으면 queue/ 에서 새로 만들어 업로드 -> done/
"""
import os, sys, json, glob, datetime, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KST = datetime.timezone(datetime.timedelta(hours=9))
now = datetime.datetime.now(KST)
today = now.strftime('%Y-%m-%d')
MAX = int(os.environ.get('MAX_PER_DAY') or 10)
MODE = os.environ.get('UPLOAD_MODE') or 'hold'
DRY = os.environ.get('DRY_RUN') == '1'
if os.path.exists(f'{ROOT}/PAUSE'):  # 목소리 등 결정 대기 중엔 제작·업로드 잠시 멈춤
    print('PAUSE 파일이 있어 이번 실행은 건너뜀', flush=True); sys.exit(0)

def summary(s):
    print(s, flush=True)
    with open(os.environ.get('GITHUB_STEP_SUMMARY', '/dev/null'), 'a') as f: f.write(s + '\n')

def count_today(folder, key):
    n = 0
    for p in glob.glob(f'{ROOT}/{folder}/*.json'):
        try:
            if json.load(open(p, encoding='utf-8')).get(key, '').startswith(today): n += 1
        except Exception: pass
    return n

def save(v, folder, name):
    os.makedirs(f'{ROOT}/{folder}', exist_ok=True)
    json.dump(v, open(f'{ROOT}/{folder}/{name}', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def gh(*a): return subprocess.run(['gh', *a], check=True, capture_output=True, text=True).stdout

def do_upload(v, mp4, jpg, name):
    from upload import upload
    vid, st = upload(mp4, v, jpg)
    v.update({'video_id': vid, 'url': f'https://youtu.be/{vid}', 'uploaded_kst': datetime.datetime.now(KST).isoformat(timespec='seconds'), 'yt_status': st})
    save(v, 'done', name)
    summary(f'### 업로드 완료\n- {v["title"]}\n- https://youtu.be/{vid} ({v.get("minutes")}분)\n- 상태: {st.get("privacyStatus")} / {st.get("uploadStatus")}')
    if st.get('privacyStatus') == 'private' and os.environ.get('YT_PRIVACY', 'public') != 'private':
        summary('⚠️ 공개로 요청했지만 비공개로 잠겼습니다. API 감사(audit) 통과 전입니다. UPLOAD_MODE 를 hold 로 돌려 두세요.')

if MODE == 'api':
    if count_today('done', 'uploaded_kst') >= MAX:
        summary(f'오늘 이미 {MAX}편 업로드 -> 건너뜀'); sys.exit(0)
    held = sorted(glob.glob(f'{ROOT}/held/*.json'))
    if held:
        p = held[0]; v = json.load(open(p, encoding='utf-8')); tag = v['release_tag']
        os.makedirs('/tmp/h', exist_ok=True)
        try:
            gh('release', 'download', tag, '-D', '/tmp/h', '--clobber')
        except subprocess.CalledProcessError:  # 보관 영상이 없으면 대기열로 돌려 다시 만들게 함
            os.replace(p, f'{ROOT}/queue/' + os.path.basename(p))
            summary(f'{tag} 보관 영상 없음 -> 대기열로 되돌림'); sys.exit(0)
        mp4 = glob.glob('/tmp/h/*.mp4')[0]; jpg = (glob.glob('/tmp/h/*.jpg') or [None])[0]
        if DRY: summary('DRY_RUN: 보관 영상 업로드 생략'); sys.exit(0)
        do_upload(v, mp4, jpg, os.path.basename(p)); os.remove(p)
        # 보관 영상은 지우지 않음: 유튜브 처리 실패 시 다시 올릴 수 있게
        sys.exit(0)
else:
    if count_today('held', 'made_kst') >= MAX:
        summary(f'오늘 이미 {MAX}편 제작 -> 건너뜀'); sys.exit(0)

q = sorted(glob.glob(f'{ROOT}/queue/*.json'))
# 다큐 내레이션 형식(queue_doc/)은 하루 1편: 오늘 아직 안 올렸으면 먼저 (원장님 요청 12-20)
def doc_today():
    for p in glob.glob(f'{ROOT}/done/*.json'):
        try:
            x = json.load(open(p, encoding='utf-8'))
            if x.get('format') == 'doc' and x.get('uploaded_kst', '').startswith(today): return True
        except Exception: pass
    return False
qd = sorted(glob.glob(f'{ROOT}/queue_doc/*.json'))
if qd and MODE == 'api' and not doc_today():
    q = qd
if not q:
    summary('대본 큐가 비어 있음 -> 건너뜀'); sys.exit(0)
path = q[0]; name = os.path.basename(path)
v = json.load(open(path, encoding='utf-8'))
print('제작 시작:', name, v['title'], flush=True)
from render import build
out = f'/tmp/{v["id"]}.mp4'; jpg = out[:-4] + '.jpg'
total, chapters = build(v, out, f'/tmp/work_{v["id"]}')
v['chapters_desc'] = chapters; v['minutes'] = round(total / 60, 1)
if DRY:
    summary(f'DRY_RUN: {v["title"]} {v["minutes"]}분 제작 완료, 업로드 생략'); sys.exit(0)
if MODE == 'api':
    do_upload(v, out, jpg, name)
else:
    tag = 'held-' + v['id']
    subprocess.run(['gh', 'release', 'delete', tag, '-y', '--cleanup-tag'], capture_output=True)  # 다시 만든 경우 옛 영상 교체
    gh('release', 'create', tag, out, jpg, '--title', v['title'][:100], '--notes', '감사 통과 전 보관 영상 (자동 업로드 대기)')
    v.update({'release_tag': tag, 'made_kst': datetime.datetime.now(KST).isoformat(timespec='seconds')})
    save(v, 'held', name)
    summary(f'### 제작·보관 완료 (업로드 대기)\n- {v["title"]} ({v["minutes"]}분)\n- Release: {tag}')
os.remove(path)
