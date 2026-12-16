# GFL2-CHA-Optimizer

소녀전선2 망명 계정의 **보유 인형, 육성 상태, 장비, 저장 편성**을 정리해 AI에 첨부할 JSON 파일 한 개로 저장하는 Windows 앱입니다. 지원하는 로그인 백업이 있으면 인형마다 화면을 캡처할 필요가 없습니다.

**[Windows x64 포터블 다운로드](https://github.com/danhk0612/GFL2-CHA-Optimizer/releases/download/v0.1.0/GFL2-CHA-Optimizer-0.1.0-portable.exe)** · [릴리즈와 SHA-256](https://github.com/danhk0612/GFL2-CHA-Optimizer/releases/latest) · [실행 안내](docs/WINDOWS_EXE.md) · [수집 범위와 출처](docs/DATA.md)

![보유 인형과 육성 상태, 장비 수량 및 내보내기 메뉴](docs/images/export.png)

화면은 가상 계정 예시입니다. 한국 서버 Steam판의 실제 백업에서 저장 편성 밖 인형과 1레벨 인형까지 확인했습니다. **게임 내 보유 총수와 육성 수치의 일치 여부는 검증 중입니다.** 화면의 — 와 JSON의 `null`은 미확인 값입니다.

## 처음 사용하기

![첫 실행 시 백업 ZIP 열기와 계정 자료 갱신 위치](docs/images/first.png)

1. EXE를 실행합니다. 설치나 Python 준비가 필요 없습니다.
2. **백업 ZIP 열기**에서 GF2-csv_exporter 1.6.2로 만든 `gfl2_user_csv_bundle.zip`을 선택합니다. ZIP을 EXE 위로 끌어 놓아도 됩니다.
3. 백업이 없다면 [외부 수집기 안내와 주의 사항](docs/WINDOWS_EXE.md)을 먼저 읽어 주세요. **계정 자료 갱신**을 선택하고 동의하면 앱이 수집기를 내려받아 검증하고 실행합니다. 권한 확인과 게임 로그인은 사용자가 진행합니다.
4. 보유 수와 누락 표시를 확인하고 오른쪽에서 내보낼 자료를 고릅니다. **미리보기**로 내용을 확인하고 **JSON 저장**을 누릅니다.

> 비공식 외부 수집기는 WinDivert로 로그인 통신을 읽습니다. 한국 운영사의 허용 여부는 확인되지 않았습니다. 외부 수집기 사용 시 관리자 권한이 필요할 수 있고 게임이 종료될 수 있습니다. 기존 ZIP을 읽을 때는 통신 수집을 시작하지 않습니다.

## 어떤 파일을 첨부할까요?

| 내보낼 자료 | 포함 범위 |
| --- | --- |
| 전체 계정 | 이번 백업에서 변환한 모든 항목. 수집 완전성은 `coverage`에서 확인 |
| 파티 구성 | 보유 인형, 저장 편성, 장착 또는 편성에 쓰인 장비 |
| 인형 상세 | 목록에서 선택한 한 명의 육성 상태와 장착 장비 |
| 장비 비교 | 미장착분을 포함한 장비와 보유 인형 |
| 조달 계획 | 보유 인형과 아이템. 재화·티켓 총액과 조달 기록은 미확인 |

![이름 검색과 인형 상세 선택 예시](docs/images/detail.png)

예를 들어 **파티 구성**으로 저장한 파일을 AI에 첨부하고 이렇게 질문할 수 있습니다.

> 저장 편성 밖의 인형도 포함해서 두 파티를 추천해 줘. 현재 장착과 저장 편성이 다르면 교체가 필요한 장비를 알려 줘. 돌파가 미확인인 인형은 0으로 가정하지 말고, 추가 확인이 필요한 항목을 따로 적어 줘.

앱은 AI를 호출하거나 계정 자료를 전송하지 않습니다. **원본 ZIP은 공유하지 마세요.** 저장한 JSON에도 보유 목록과 육성 정보가 남으므로 공개 전에 내용을 확인하세요.

## 개발 및 검증

Windows PowerShell에서 Python 3.14 x64와 한국어 Windows OCR을 사용해 검증했습니다. 소스 실행에는 Python 표준 라이브러리와 Tk가 필요합니다.

```powershell
python collector/desktop.py
python -m unittest discover -s collector
python -m pip install pyinstaller==6.22.2
./build.ps1
```

빌드 결과는 `release`에 생성됩니다. [v0.1.0 변경 사항](docs/RELEASE_NOTES_0.1.0.md)
