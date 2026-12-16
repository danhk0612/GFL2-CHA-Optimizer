# 수집 범위와 출처

한국 서버 Steam판에서 사용자가 만든 [GF2-csv_exporter 1.6.2](https://github.com/Kimbyeoungjang/GF2-csv_exporter/releases/tag/1.6.2) 로그인 백업을 검증했습니다. 이 도구는 별도 프로젝트이며 EXE에 포함하지 않습니다. 다른 서버와 다른 백업 버전의 호환성은 확인하지 않았습니다.

| 항목 | 해석 |
| --- | --- |
| 인형 | 보유 목록 기준. 저장 편성 밖과 1레벨 포함. 추가 형태는 별도 보유 인형으로 합산하지 않음 |
| 육성 | 레벨·결합도·코어 등 관측값. 도감과 일치하는 돌파 단계만 `dupes`로 기록. 스킬 설정을 전체 스킬 레벨로 해석하지 않음 |
| 장비 | 무기, 파츠와 옵션, 공용키, 성장 데이터. `Candidate`가 붙은 수치는 추정값 |
| 편성 | 저장 당시의 장비와 현재 장착을 분리. 서로 다를 수 있음 |
| 아이템 | 관측된 아이템과 수량. 재료 분류, 재화·티켓 총액과 조달 내역은 미확인 |

백업 내부 요약과 변환 수량을 대조했습니다. 게임 내 대표 인형 3명의 레벨과 상한을 대조했습니다. 전체 보유 명단과 육성 상태를 모두 대조하기 전까지 `coverage`는 부분 확인(`partial`) 또는 미확인(`unknown`)으로 유지합니다. 일부 편성이나 OCR 결과만으로 전체 보유를 판정하지 않습니다.

## 보유 수와 돌파 검증

2026년 12월 16일 기준으로 [12월 10일 한국 서버 공지](https://steamcommunity.com/app/3308670/allnews/?l=koreana)와 [12월 12일 공개 인형 목록](https://www.gachatiers.com/ko/girls-frontline-2-exilium/characters/)을 참고했습니다. 공개 목록의 63명 중 네메시스·연광을 기본 인형과 묶으면 62명입니다. 여기서 정비실 미보유 수를 빼면 검증 계정의 백업 수량과 일치했습니다. 한국 서버 공식 총수와 직접 대조한 결과는 아닙니다. 버전과 추가 형태에 따라 달라지므로 이 숫자를 앱에 고정하지 않습니다.

게임의 돌파 표시 –는 명함입니다. 지원 도감과 일치하고 원본 rank가 비어 있으며 상태가 `field_absent`일 때 앱에 `0*`를 표시합니다. 이 경우 JSON에 `dupesCandidate: 0`을 추가하고 원본 `rank`와 확정값 `dupes`는 null로 유지합니다. 실제 0이 명시되어 도감과 일치할 때는 `dupes: 0`입니다.

## JSON 읽기

`selection.mode`는 선택한 내보내기 범위입니다. `coverage`는 원본에서 확인한 범위입니다. 선택에서 빠진 항목이나 빈 목록으로 미보유를 단정할 수 없습니다. `columns`와 `rows`를 같은 순서로 읽고 옵션 배열에는 `optionColumns`를 적용합니다. `key`는 파일 안에서만 쓰는 참조입니다. `typeId`는 `reference`의 분류별 이름과 연결됩니다.

인형 이름은 수집기 참조 팩의 한국어 업적 조건에 있는 인형 ID와 이름을 사용했습니다. [GF2Tools-api 도감](https://github.com/Kimbyeoungjang/GF2Tools-api/blob/c7d6ccd941c6c52b4dd6029b58e29d283c5ccd69/api/v1/manifest.json)과 [GF2Tools](https://github.com/Kimbyeoungjang/GF2Tools)에서 명칭을 확인했습니다. 버전이 맞지 않으면 ID로 유지합니다. 게임과 각 외부 도구의 권리는 각 권리자에게 있습니다.
