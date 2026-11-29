# OpenAI 가상 피팅 실행

1. backend 폴더에서 가상환경에 패키지를 설치합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

이미 .env가 있다면 복사하지 말고 필요한 항목만 추가하세요.
.env의 OPENAI_API_KEY에 본인 키를 입력하세요. 키를 앱 코드에 넣지 마세요.
기본 모델은 gpt-image-2, 품질은 low입니다. 품질은 medium 또는 high로 변경할 수 있습니다.
계정의 모델 접근 권한과 API 잔액이 필요합니다. 생성 결과는 실제 상품 착용을 보장하지 않습니다.

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

2. client 폴더에서 npm start를 실행합니다. 휴대폰과 PC를 같은 Wi-Fi에 연결하세요.
앱의 서버 주소를 http://PC의-IPv4:8000으로 변경하세요(ipconfig에서 확인).
웹 테스트 시 CORS_ORIGINS에 실제 Expo 웹 origin을 추가하세요.

3. 사람 사진과 옷 사진(JPG/PNG/WEBP, 각각 10MB 이하)을 선택하고
가상 피팅 생성 버튼을 한 번 누릅니다. 스타일 프리셋은 이 생성 요청에 사용되지 않습니다.
결과 이미지는 backend/results에 저장됩니다. 원본 두 장은 이 엔드포인트에서 저장하지 않습니다.

POST /try-on: multipart person_photo, cloth_photo
GET /results/{result_id}: 생성된 PNG
기존 POST /sessions는 그대로 유지합니다.

자동 재시도는 비활성화되어 있습니다. 타임아웃이나 통신 오류 이후 재생성은
추가 과금될 수 있습니다. 생성 버튼을 누르기 전 OpenAI 대시보드의 예산을 확인하세요.
동시 생성 제한은 단일 서버 프로세스 기준입니다.

현재 인증 없는 로컬 개발용 서버입니다. 인터넷에 공개하기 전 사용자 인증,
사용자별 요청 제한 및 결과 접근 제어를 추가해야 합니다.
결과 파일은 자동 삭제되지 않으므로 필요 없어진 사진은 직접 정리하세요.

## 의류 등록, 추천, 코디 피팅

- GET /styles — 스타일 ID와 한글 이름
- GET /clothes?category=top — 기존 상품과 공개 등록 의류
- POST /clothes — multipart photo, name, category(top/bottom/outer), public(기본 false)
- GET /clothes/{item_id}/image — 공개 의류 이미지
- GET /recommendations?style=street&include_outer=true — 추천 조합 최대 3개
- POST /try-on/outfit — multipart person_photo와 추천 item_ids를 필드명 반복으로 전송

업로드 분류에는 data/style_run/style_classifier.pt와 로컬 CLIP 캐시가 필요합니다.
새 PC라면 인터넷이 연결된 환경에서
`hf download openai/clip-vit-base-patch32 --include config.json preprocessor_config.json model.safetensors`
로 캐시를 준비합니다. 분류에는 OpenAI API 키가 필요 없고 피팅에서만 사용합니다.
공개 등록 의류는 SQLite에 저장됩니다. 비공개 등록은 현재 목록·이미지 조회·추천 대상에서
빠지며, 계정 기반 개인 옷장 조회는 지원하지 않습니다.
기존 상품은 라벨 기준, 등록 의류는 모델 점수 기준으로 선택한 스타일에 가까운
상의·하의·선택 아우터 조합을 추천합니다. 현재 순위에는 사용자 신체 사진이나 색상 점수가 사용되지 않습니다.
