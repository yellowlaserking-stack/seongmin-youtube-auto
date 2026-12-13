"""YouTube Data API v3 업로드 (refresh token 사용, 외부 라이브러리 없이 requests만).

환경변수: YT_CLIENT_ID, YT_CLIENT_SECRET, (YT_REFRESH_TOKEN 또는 auth/refresh_token.enc), (선택) YT_PRIVACY=public|unlisted|private
"""
import os, json, sys, time
import requests

def refresh_token():
    rt = os.environ.get('YT_REFRESH_TOKEN')
    if rt: return rt
    enc = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'auth', 'refresh_token.enc')
    import subprocess
    return subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-pass', 'env:YT_CLIENT_SECRET', '-in', enc],
                          check=True, capture_output=True).stdout.decode().strip()

def access_token():
    r = requests.post('https://oauth2.googleapis.com/token', data={
        'client_id': os.environ['YT_CLIENT_ID'],
        'client_secret': os.environ['YT_CLIENT_SECRET'],
        'refresh_token': refresh_token(),
        'grant_type': 'refresh_token'}, timeout=60)
    r.raise_for_status()
    return r.json()['access_token']

FOOTER = ("\n\n※ 이 영상의 진행자(의사·간호사)는 AI로 만든 가상 인물(AI 가상 진행자)이며 실존 인물과 관계없습니다.\n"
          "※ 일반적인 건강 정보이며 개인의 진단이나 치료를 대신하지 않습니다. 증상이 있으면 의료기관에서 진료를 받으세요.\n\n"
          "📍 안산 성민의원 | 경기도 안산시 단원구 중앙대로 457, 2~4층 (안산역 앞)\n☎ 031-493-7572")

def upload(video_path, v, thumb=None):
    tok = access_token()
    desc = v.get('desc', '')
    if v.get('chapters_desc'):
        desc += '\n\n' + v['chapters_desc']
    desc = (desc + FOOTER)[:4900]
    body = {
        'snippet': {
            'title': v['title'][:100],
            'description': desc,
            'tags': v.get('tags', [])[:30],
            'categoryId': '27',  # Education
            'defaultLanguage': 'ko', 'defaultAudioLanguage': 'ko',
        },
        'status': {
            'privacyStatus': os.environ.get('YT_PRIVACY', 'public'),
            'selfDeclaredMadeForKids': False,
            'containsSyntheticMedia': True,  # '변경되거나 합성된 콘텐츠' 표시
            'embeddable': True,
        },
    }
    size = os.path.getsize(video_path)
    r = requests.post(
        'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
        headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json; charset=UTF-8',
                 'X-Upload-Content-Type': 'video/mp4', 'X-Upload-Content-Length': str(size)},
        data=json.dumps(body), timeout=60)
    if r.status_code >= 300:
        print(r.status_code, r.text); r.raise_for_status()
    url = r.headers['Location']
    CH = 32 * 1024 * 1024
    pos = 0
    with open(video_path, 'rb') as f:
        while pos < size:
            f.seek(pos); chunk = f.read(CH); end = pos + len(chunk) - 1
            for i in range(6):
                try:
                    rr = requests.put(url, data=chunk, headers={'Authorization': f'Bearer {tok}',
                        'Content-Range': f'bytes {pos}-{end}/{size}'}, timeout=600)
                    break
                except requests.RequestException as e:
                    print('chunk retry', e); time.sleep(5 * (i + 1))
            else:
                raise RuntimeError('upload failed')
            if rr.status_code in (200, 201):
                vid = rr.json()['id']; break
            if rr.status_code == 308:
                rng = rr.headers.get('Range')
                pos = int(rng.split('-')[1]) + 1 if rng else 0
                print(f'uploaded {pos * 100 // size}%', flush=True)
                continue
            print(rr.status_code, rr.text); rr.raise_for_status()
    print('VIDEO_ID', vid, flush=True)
    if thumb and os.path.exists(thumb):
        t = requests.post(f'https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}',
                          headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'image/jpeg'},
                          data=open(thumb, 'rb').read(), timeout=120)
        print('thumbnail', t.status_code, t.text[:200] if t.status_code >= 300 else 'ok')
    # 실제 공개 상태 확인 (미감사 프로젝트면 private로 잠김)
    s = requests.get(f'https://www.googleapis.com/youtube/v3/videos?part=status&id={vid}',
                     headers={'Authorization': f'Bearer {tok}'}, timeout=60).json()
    st = s.get('items', [{}])[0].get('status', {})
    print('STATUS', json.dumps(st, ensure_ascii=False))
    return vid, st

if __name__ == '__main__':
    v = json.load(open(sys.argv[1], encoding='utf-8'))
    upload(sys.argv[2], v, sys.argv[3] if len(sys.argv) > 3 else None)
