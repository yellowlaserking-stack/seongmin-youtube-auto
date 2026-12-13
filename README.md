# 안산 성민의원 유튜브 자동 제작·업로드

원장님 PC 없이 GitHub Actions(클라우드)에서 돌아갑니다.

1. `queue/` 에 대본(JSON)이 쌓여 있습니다. (Claude 예약 작업이 주기적으로 보충)
2. 하루 최대 `MAX_PER_DAY`편(기본 10편), 한국시간 07~23시 사이 정해진 시각마다 한 편씩:
   대본 → AI 의사·간호사 음성(edge-tts) → 영화풍 화면·자막(PIL+ffmpeg) → YouTube 업로드
3. 올린 대본은 `done/` 으로 옮겨지고 영상 주소가 기록됩니다.

## 업로드 설정
- 공개, 아동용 아님, '변경되거나 합성된 콘텐츠' 표시, 설명란에 'AI 가상 진행자' 고지
- 카테고리: 교육(27)

## 설정값 (Settings → Secrets and variables → Actions)
- Secrets: `YT_CLIENT_ID`, `YT_CLIENT_SECRET` (refresh token 은 "유튜브 채널 연결" 워크플로가 암호화해 auth/ 에 저장)
- Variables: `MAX_PER_DAY` (하루 편수), `YT_PRIVACY` (public/unlisted/private), `UPLOAD_MODE` (hold=감사 전 보관만, api=업로드)

## 주의
- Google API 감사(audit) 통과 전에는 API로 올린 영상이 '비공개'로 잠깁니다.
- 진행자는 실존 인물이 아닌 AI 가상 인물입니다. 실존 인물(유명인) 닮은 얼굴은 쓰지 않습니다.
- 대본 형식: `queue/L001_*.json` 참고 (chapters[].lines = [["D"|"N", "문장"], ...], D=의사, N=간호사)
