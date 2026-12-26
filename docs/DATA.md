# 수집 범위와 출처

한국 서버 Steam판에서 사용자가 만든 [GF2-csv_exporter 1.6.2](https://github.com/Kimbyeoungjang/GF2-csv_exporter/releases/tag/1.6.2) 로그인 백업을 검증했습니다. 이 도구는 별도 프로젝트이며 EXE에 포함하지 않습니다. 나머지 버전의 변환은 공개된 형식과 합성 ZIP으로 검사했습니다. 다른 서버 및 실제 향후 패치에서의 동작은 미확인입니다.

## 백업 호환성

| 수집기 | 계정 계약 | CSV 스키마 | 정상 완료 표시 |
| --- | --- | --- | --- |
| [1.6.0](https://github.com/Kimbyeoungjang/GF2-csv_exporter/blob/1.6.0/README.md) | 35 | 17 | `all_12_decoded_without_error` |
| [1.6.1](https://github.com/Kimbyeoungjang/GF2-csv_exporter/blob/1.6.1/README.md) 및 1.6.2 | 36 | 17 | `all_13_decoded_without_error` |
| 이후 정식 버전의 백업 | 36 | 17 | 동일한 완료 표시와 기존 필수 구조를 모두 검사 |

백업 스키마 1, 정상 로그인 완료, 내장 상태 파일 및 필수 열을 확인합니다. [지원 계약과 완료 조건](https://github.com/Kimbyeoungjang/GF2-csv_exporter/blob/1.6.2/src/gfl2_packet_csv/bundle_import.py#L123-L146)이 맞아도 읽는 표의 바이트 수, SHA-256, 행 수, 주요 참조가 일치해야 합니다. 추가 열은 읽지 않으며 새 장비 분류는 해석 가능한 나머지 자료와 분리해 `unsupportedEquipmentKind`로 알립니다. 필수 파일이나 열이 사라지면 변환을 중단합니다.

`metadata.sourceVersion`은 백업을 만든 수집기 버전입니다. 더 새로운 수집기의 백업이 검사에 통과하면 `newerExporterCompatibleSchema`로 표시합니다. 게임 패치로 항목의 의미가 바뀌면 형식 검사만으로는 알아낼 수 없습니다. 6을 넘는 인형 돌파 수치는 `rank`에 남기고 `dupes`를 미확인으로 처리합니다.

| 항목 | 해석 |
| --- | --- |
| 인형 | 보유 목록 기준. 저장 편성 밖과 1레벨 포함. 추가 형태는 별도 보유 인형으로 합산하지 않음 |
| 육성 | 레벨·결합도·코어 등 관측값. 도감과 일치하는 돌파 단계만 `dupes`로 기록. 스킬 설정을 전체 스킬 레벨로 해석하지 않음 |
| 장비 | 무기, 파츠와 옵션, 공용키, 성장 데이터. `Candidate`가 붙은 수치는 추정값 |
| 편성 | 저장 당시의 장비, 코어 레벨, 스킬 설정과 현재 장착을 분리. 서로 다를 수 있음 |
| 아이템 | 관측된 아이템과 수량. 재료 분류, 재화·티켓 총액과 조달 내역은 미확인 |

백업 내부 요약과 변환 수량을 대조했습니다. 게임 내 대표 인형 3명의 레벨과 상한을 대조했습니다. 전체 보유 명단과 육성 상태를 모두 대조하기 전까지 `coverage`는 부분 확인(`partial`) 또는 미확인(`unknown`)으로 유지합니다. 일부 편성이나 OCR 결과만으로 전체 보유를 판정하지 않습니다.

## 보유 수와 돌파 검증

2026년 12월 16일 기준으로 [12월 10일 한국 서버 공지](https://steamcommunity.com/app/3308670/allnews/?l=koreana)와 [12월 12일 공개 인형 목록](https://www.gachatiers.com/ko/girls-frontline-2-exilium/characters/)을 참고했습니다. 공개 목록의 63명 중 네메시스·연광을 기본 인형과 묶으면 62명입니다. 여기서 정비실 미보유 수를 빼면 검증 계정의 백업 수량과 일치했습니다. 한국 서버 공식 총수와 직접 대조한 결과는 아닙니다. 버전과 추가 형태에 따라 달라지므로 이 숫자를 앱에 고정하지 않습니다.

게임의 돌파 표시 –는 명함입니다. 지원 도감과 일치하고 원본 rank가 비어 있으며 상태가 `field_absent`일 때 앱에 `0*`를 표시합니다. 이 경우 JSON에 `dupesCandidate: 0`을 추가하고 원본 `rank`와 확정값 `dupes`는 null로 유지합니다. 실제 0이 명시되어 도감과 일치할 때는 `dupes: 0`입니다.

## JSON 읽기

무기의 `attachmentSlots`는 백업에서 관측한 슬롯입니다. 각 슬롯의 `attachmentKey`로 파츠를 찾습니다. 슬롯 목록이 없는 무기는 관측되지 않은 경우이므로 빈 슬롯으로 단정할 수 없습니다. 저장 편성에서 참조한 파츠의 현재 무기가 내보내기 범위 밖이면 `ownerOutsideSelection`이 표시됩니다.

공용키와 성장 데이터의 `ownerState`는 장착(`linked`), 미장착(`unequipped`), 미확인(`unknown`)으로 구분합니다. 저장 편성의 `skillVariants`에는 설정별 활성 여부와 스킬 순서, ID, 매개변수 코드가 포함됩니다. 스킬 레벨은 이 값에서 추정하지 않습니다.

`selection.mode`는 선택한 내보내기 범위입니다. `coverage`는 원본에서 확인한 범위입니다. 선택에서 빠진 항목이나 빈 목록으로 미보유를 단정할 수 없습니다. `columns`와 `rows`를 같은 순서로 읽고 옵션 배열에는 `optionColumns`를 적용합니다. `key`는 파일 안에서만 쓰는 참조입니다. `typeId`는 `reference`의 분류별 이름과 연결됩니다.

## 도감과 이름표

`metadata.catalogVersion`은 백업의 참조 팩 SHA-256이고 `reference.version`은 실제로 연결한 도감의 버전입니다. [GF2Tools-api의 공개 목록](https://github.com/Kimbyeoungjang/GF2Tools-api/blob/main/api/v1/manifest.json)과 승인 정보에서 참조 해시와 원본 테이블 번호를 대조합니다. 도감 파일의 크기·해시·내부 버전·필수 항목을 검사한 뒤 `datasets.dolls.items`의 `id`와 `name_ko`로 이름을 연결합니다.

기존에 저장한 도감과 [table.1229131.5](https://github.com/Kimbyeoungjang/GF2Tools-api/blob/c7d6ccd941c6c52b4dd6029b58e29d283c5ccd69/api/v1/manifest.json), [table.1216453.12](https://github.com/Kimbyeoungjang/GF2Tools-api/blob/fecd3287d5f5b181c7424c388310dc19530bc6f9/api/v1/manifest.json)를 우선 사용합니다. 나머지 공개 보관 참조는 최근 변경 이력 12건 안에서 일치하는 승인 도감을 찾습니다. 조회 제한, 인터넷 연결, 보관 이력에 따라 찾지 못할 수 있습니다.

일치하는 도감이 없으면 `catalogUnavailable`로 표시합니다. 내장 이름표는 같은 한국어 이름을 확인한 참조 팩에 한해서만 사용합니다. 알 수 없는 인형은 ID와 관측값을 유지합니다. 게임과 각 외부 도구의 권리는 각 권리자에게 있습니다.
