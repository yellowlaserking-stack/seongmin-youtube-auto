"""한 번만 실행: Google 동의 후 받은 code 로 refresh token 발급.
1) python tools/get_token.py url   -> 동의 링크 출력 (원장님이 '안산 성민의원' 채널 선택 후 허용)
2) 허용 후 브라우저 주소창의 http://localhost/?code=... 전체를 복사
3) python tools/get_token.py code '<주소 전체>'  -> refresh token 출력 (GitHub secret YT_REFRESH_TOKEN 에 저장)
환경변수 YT_CLIENT_ID, YT_CLIENT_SECRET 필요.
"""
import os, sys, urllib.parse, requests
CID, SEC = os.environ['YT_CLIENT_ID'], os.environ['YT_CLIENT_SECRET']
REDIR = 'http://localhost'
SCOPES = 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.force-ssl'
if sys.argv[1] == 'url':
    print('https://accounts.google.com/o/oauth2/v2/auth?' + urllib.parse.urlencode({
        'client_id': CID, 'redirect_uri': REDIR, 'response_type': 'code', 'scope': SCOPES,
        'access_type': 'offline', 'prompt': 'consent select_account'}))
else:
    s = sys.argv[2]
    code = urllib.parse.parse_qs(urllib.parse.urlparse(s).query).get('code', [s])[0]
    r = requests.post('https://oauth2.googleapis.com/token', data={'code': code, 'client_id': CID, 'client_secret': SEC,
                      'redirect_uri': REDIR, 'grant_type': 'authorization_code'}, timeout=60)
    r.raise_for_status(); print(r.json().get('refresh_token'))
