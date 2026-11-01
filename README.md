# FIVE HOME 백엔드

보드 → 백엔드 → 웹 → 백엔드 → 앱/보드 로 명령과 결과를 중계하는 서버입니다. (개발문서 4장 API01~08 기준)

## 실행 방법 (Git Bash 기준)

```bash
python -m venv .venv
source .venv/Scripts/activate        # 윈도우 Git Bash. (맥/리눅스는 source .venv/bin/activate)
pip install -r requirements.txt
python -m app.main
```

서버가 켜지면 `http://localhost:8765/health` 에서 상태를 볼 수 있어요.

## 접속 경로

| 누가 | 주소 | 보내는 것 | 받는 것 |
|---|---|---|---|
| 모바일 앱 | `ws://PC주소:8765/` | `demo_start` | `command_update`, `connection_update` |
| 보드 | `ws://PC주소:8765/board` | `command_request` | `speak_result` |
| 웹(Three.js) | `ws://PC주소:8765/web` | `apply_result` | `apply_command` |

앱은 기존 테스트 서버와 같은 주소(포트 8765, 경로 없음)라서 설정을 바꿀 필요가 없어요.

## 처리 흐름

1. 보드가 `command_request` 전송 (request_id, recognized_text, command)
2. 백엔드가 명령 검증 (허용 함수/키/범위). 실패하면 `INVALID_COMMAND` / `INVALID_ARGUMENT`
3. 웹에 `apply_command` 전달 → 앱에는 `analyzing` → `applying` 표시
4. 웹이 `apply_result` 회신 → 앱에 `completed`, 보드에 `speak_result`
5. 웹이 없거나 5초 안에 답이 없으면 `WEB_DISCONNECTED` / `TIMEOUT` (완료로 표시하지 않음)

## 혼자 시험하기 (다른 팀원 파트 없이)

서버를 켜둔 상태에서 새 터미널에서:

```bash
python tests/run_flow.py                    # 자동 시험 10개
python tests/fake_clients.py app            # 가짜 앱
python tests/fake_clients.py web            # 가짜 웹
python tests/fake_clients.py board ac 23    # 가짜 보드: 에어컨 23도
```

## 팀원별로 맞춰야 할 것

**최미주 (웹)** - 코드 수정 없음. 웹 화면의 주소칸에 아래처럼 `/web`을 붙여서 연결하면 돼요.
`ws://백엔드PC주소:8765/web`  (또는 `index.html?ws=ws://백엔드PC주소:8765/web` 로 열기)
기본값 `ws://localhost:8765`는 경로가 없어서 앱으로 인식되니, 기본값을 `/web` 포함으로 바꿔주면 편해요.

**김진오 (앱)**
1. `MainActivity.kt`의 `SERVER_URL`을 백엔드를 실행하는 PC의 IP로 바꾸기. (PC에서 `ipconfig` -> IPv4 주소)
2. 앱은 자기가 보낸 요청(`activeRequestId`)의 응답만 화면에 보여줘요. 보드가 시작한 명령도 보이게 하려면
   `if (requestId == activeRequestId) {` 를 `if (activeRequestId == null || requestId == activeRequestId) {` 로 한 줄 수정.

**신현규·김완진 (보드)** - 보드는 `ws://백엔드PC주소:8765/board` 로 접속해서 `command_request`를 보내면 돼요.
```json
{"type":"command_request","schema_version":"1.0","request_id":"<UUID>",
 "recognized_text":"에어컨 23도로 해줘",
 "command":{"function":"control_special_feature","arguments":{"object":2,"type":1,"value":23}}}
```
모델 출력(DSL)을 파싱하지 않고 그대로 보내도 돼요. `command` 대신 `dsl` 필드를 쓰면 서버가 JSON으로 바꿔줘요.
```json
{"type":"command_request","schema_version":"1.0","request_id":"<UUID>",
 "recognized_text":"에어컨 23도로 해줘",
 "dsl":"<five_1>(object=2, type=1, value=23)<five_end>"}
```
설명 문구가 앞뒤에 붙은 출력은 거부해요(엄격 모드). 결과는 같은 연결로 `speak_result`(message, success)가 오고, TTS는 이 message를 읽으면 돼요.
서버는 값이 허용 범위인지만 확인할 수 있고, 모델이 문장을 잘못 이해한 경우(예: 조명을 블라인드로 착각)는 걸러내지 못해요.

## 아직 팀 합의가 필요한 것
- 보드 <-> 백엔드를 WebSocket으로 할지 HTTP로 할지 (지금은 WebSocket 구현)
- 모두 같은 Wi-Fi에 연결되어야 하고, 백엔드 PC의 방화벽이 8765 포트를 막지 않아야 해요.
