# 의류 데이터 전처리

프로젝트 루트(C:\fitme)에서 실행합니다. Pillow만 필요하며 API 요금이나 GPU가 필요하지 않습니다.

```powershell
backend\.venv\Scripts\python.exe backend\tools\preprocess_dataset.py --output dataset_preprocessed_sample --limit 12
```

샘플의 previews/comparison_*.jpg를 확인한 후 전체를 별도 출력 폴더에 처리합니다.

```powershell
backend\.venv\Scripts\python.exe backend\tools\preprocess_dataset.py --output dataset_preprocessed
```

원본은 수정하지 않습니다. 기존 결과를 덮어쓰지 않으므로 재실행 시 새 출력 폴더를 지정하세요.

- images/: 알파 경계 기반 크롭, 비율 유지, 5% 여백, 512×512 밝은 회색 RGB JPG
- manifest.jsonl: 원본 JSON을 metadata에 보존하고 크롭 좌표, 해시, 검수 사유 추가
- review.csv: 모든 처리 결과와 검수/제외 후보 목록
- previews/: 원본과 가공본 4쌍씩 비교하는 이미지
- summary.json: 카테고리별 개수, 상태, 검수 사유 집계

알파 마스크를 축소한 뒤 연결 성분을 찾아 작은 독립 찌꺼기만 제거합니다.
큰 바닥 영역이나 옷에 붙은 배경은 남을 수 있습니다. 얇은 끈 등 작은 디테일도
제거될 가능성이 있으므로 가공 전후를 확인해야 합니다. 완전 불투명 사진은 배경을
자동 제거하지 않습니다. 투명 영역조차 옷만인지 자동 판정하지는 않습니다.

review는 폐기라는 뜻이 아닙니다. 투명 알파는 의류 분할 마스크가 아니고,
상의/신발/손이 함께 남을 수 있습니다. 색상 추출용 garment mask는 아직 생성하지 않습니다.
approved_for_training은 휴리스틱 검사를 통과했는지만 표시하며 의미상 정답을 보장하지 않습니다.
문제가 표시된 사진은 false로 두고 검수 후 승인할 데이터입니다.
CSV 편집만으로 manifest가 자동 수정되지는 않습니다.
분류에 적합한 이미지인지, category가 맞는지 검수하고 다음 학습 단계에서 승인 목록을 적용하세요.
동일 픽셀 중복은 제외 대상으로 표시하고, dHash 유사 이미지는 확인 후보로만 표시합니다.

현재 도구는 학습/검증/테스트를 나누지 않습니다. 추후 goods_no와 중복 그룹 단위로
분리하고, CLIP 입력에는 해당 모델의 공식 전처리기를 사용해야 합니다.
