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
| 모바일 앱 | `ws://PC주소:8765/` | `demo_start`, `command_request`, `stt_result` | `command_update`, `connection_update`, `stt_result` |
| 보드(앱 포함) | `ws://PC주소:8765/board` | `command_request`, `stt_result` | `speak_result`, `command_update`, `connection_update` |
| 웹(Three.js) | `ws://PC주소:8765/web` | `apply_result`, `state_report` | `apply_command`, `state_sync` |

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
python tests/test_units.py                  # 서버 없이 되는 단위 시험 (안내 문구, DSL 파서)
python tests/run_flow.py                    # 자동 시험 (서버를 켜둔 상태에서)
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
설명 문구가 앞뒤에 붙은 출력은 거부해요(엄격 모드).
모델이 모호한 요청에 내는 확인 요청 `<five_3>(confirm=1)<five_end>`는 웹에 보내지 않고, 보드와 앱에 `NEED_CONFIRMATION` +
"잘 못 알아들었어요. 다시 말씀해 주세요."를 바로 돌려줘요. (임시 처리. 문구와 앱 표시 방식은 팀 합의 필요) 결과는 같은 연결로 `speak_result`(message, success)가 오고, TTS는 이 message를 읽으면 돼요.
서버는 값이 허용 범위인지만 확인할 수 있고, 모델이 문장을 잘못 이해한 경우(예: 조명을 블라인드로 착각)는 걸러내지 못해요.

## 앱이 요청을 보내는 두 가지 방법

STT를 탑재한 앱이 서버에 명령을 보내는 길은 둘 다 열려 있어요. 앱이 접속한 경로에 맞춰 쓰면 돼요.

| 앱이 접속한 경로 | 요청 | 앱이 받는 것 |
|---|---|---|
| `/board` (11-11 결정: 보드 앱 하나로 정리) | `command_request`, `stt_result` | `command_update`(분석 중, 적용 중, 완료/실패), `connection_update`, 그리고 `speak_result` |
| `/` 또는 `/app` | `command_request`, `stt_result` | `command_update`, `connection_update` (`speak_result`는 오지 않아요) |

- 요청 형식은 보드의 `command_request`와 같아요(`schema_version` `"1.0"`, `request_id`, `recognized_text`, `command` 또는 `dsl`).
- `/board` 연결은 이제 `speak_result`뿐 아니라 `command_update`, `connection_update`도 받아요. **모르는 type의 메시지는 무시하도록** 보드 쪽 코드를 확인해주세요.
- `/`로 보낸 앱 요청의 결과는 보드에 음성 안내(`speak_result`)로 가지 않아요. 보드가 보낸 요청만 보드가 읽어요.
- `stt_result`는 보낸 연결에는 되돌려주지 않고 다른 앱에만 전달해요.

## 음성 인식 결과(stt_result) 전달

보드가 STT를 마치면 바로 `stt_result`를 보내고, 서버는 **내용을 바꾸지 않고 연결된 모든 앱에 그대로** 넘겨요.
앱 화면에 "들은 말"을 명령 처리보다 먼저 보여주려는 용도예요.
```json
{"type":"stt_result","schema_version":"1.0","request_id":"<UUID>","recognized_text":"에어컨 이십삼도로 해줘"}
```
- 필수는 `type`이 `stt_result`인 것과 문자열 `recognized_text`뿐이에요. 없으면 앱에 전달하지 않고 서버 로그에만 남겨요(빈 문자열은 전달).
- 그 밖의 필드(`request_id`, `schema_version`, 추가 필드)는 서버가 검사하거나 바꾸지 않고 그대로 가요.
  그래서 **보드가 보내는 필드 이름과 앱이 읽는 필드 이름이 서로 같아야 해요.**
- 같은 `request_id`로 이어서 오는 `command_request`와 `command_update`는 기존대로 동작해요.
- 가짜 보드로 시험: `python tests/fake_clients.py board stt "에어컨 이십삼도로 해줘"`

## 11-05 회의 결정 반영 현황

**백엔드에 반영함**
1. 귀가(scene=4)·기상(scene=5) 장면 추가. `app/validation.py`의 `SCENES`, `app/messages.py`의 `SCENE_NAMES`.
   서버는 4, 5를 허용해서 웹으로 전달하지만, **웹이 4, 5를 구현하기 전에는 웹이 거부해서 `INVALID_ARGUMENT`로 실패**해요.
2. 기기 상태 저장 (백엔드가 기준 저장소). 웹이 보낸 적용 결과를 서버가 기록하고, 서버를 껐다 켜도 이어받도록
   `state.json` 파일에 저장해요(깃에는 안 올라가요. 저장을 끄려면 환경변수 `FIVE_HOME_STATE_FILE=` 를 빈 값으로).
   브라우저 `http://localhost:8765/health` 의 `devices`에서도 볼 수 있어요. 기록이 없을 때는 기본 상태로 시작해요(아래 표).
3. 웹이 연결될 때 서버가 최신 상태를 `state_sync` 메시지로 내려줘요 (아래 형식).
4. 값을 바꾸면 전원도 켬: 에어컨 온도·풍량·모드, TV 볼륨·채널을 바꾸면 서버도 그 기기의 전원을 켜짐으로 기록해요.
   꺼져 있던 기기가 켜진 경우 안내 문구에 덧붙여요. 예) "TV 볼륨을 30으로 맞췄어요. TV도 같이 켰어요."
5. 상대 명령은 이번 학기에 구현하지 않음: 기존 확인 요청(`five_3`) 처리 그대로 "잘 못 알아들었어요. 다시 말씀해 주세요."
6. 모델 출력 파싱은 백엔드가 함: 보드는 `dsl` 필드에 그대로 보내면 돼요 (`five_0~3` 모두 읽음).

**state_sync 형식 (서버 -> 웹, 웹이 접속할 때마다 한 번)**
```json
{"type":"state_sync","schema_version":"1.0","state_version":8,
 "devices":{"1":{"power":true},"2":{"power":true,"temperature":23},
            "3":{"position":0},"4":{"power":true,"volume":40}}}
```
- `devices`의 키는 기기 번호(1 조명, 2 에어컨, 3 블라인드, 4 TV), 값은 `apply_result`의 `device_results[].state`와 같은 이름이에요.
- 서버를 처음 켰거나 아직 기록이 없어도 `devices`에는 **항상 4대가 기본 상태로** 들어 있어요(아래 표).
  서버가 "꺼져 있던 기기를 켰는지" 알아야 "에어컨도 같이 켰어요" 안내를 붙일 수 있어서, 기록이 없을 때도 기본값으로 시작해요.

| 기기 | 기본 상태 (웹 시뮬레이터의 처음 상태와 같음) |
|---|---|
| 1 조명 | `power` 꺼짐 |
| 2 에어컨 | `power` 꺼짐, `temperature` 24, `fan` 2, `mode` 1 |
| 3 블라인드 | `position` 100 (활짝 열림) |
| 4 TV | `power` 꺼짐, `volume` 20, `channel` 1 |

- 웹의 처음 상태가 바뀌면 `app/main.py`의 `DEFAULT_DEVICE_STATE`도 같이 바꿔주세요.
- 서버가 기록한 상태를 기본값으로 되돌리려면 서버를 끄고 `state.json` 파일을 지운 뒤 다시 켜면 돼요.
- 웹 화면에서 직접 누른 버튼(음성 명령이 아닌 수동 조작)은 웹이 `state_report`로 알려줘요(위 형식). 웹이 서버에 연결되지 않은 동안 바꾼 건 서버가 알 수 없어요.
- 웹의 `state_version`은 새로고침하면 0부터 다시 시작해서, 서버는 순서 판단에 쓰지 않고 자기 번호를 따로 관리해요.
- 지금 웹은 모르는 type을 로그만 남기고 무시하니까, 웹이 이 메시지를 처리하도록 만들기 전에도 깨지지 않아요.

**state_report 형식 (웹 -> 서버, 웹 화면에서 버튼으로 직접 바꿨을 때)**
```json
{"type":"state_report","schema_version":"1.0",
 "devices":{"2":{"power":true,"temperature":26},"4":{"power":false}}}
```
- 서버는 이 상태를 기록에 합쳐서 저장해요. 그래서 웹에서 직접 켜둔 에어컨에 "에어컨 23도"를 말하면 "같이 켰어요"가 붙지 않고, 꺼둔 TV에는 붙어요.
- `devices`의 키는 기기 번호예요. 허용 항목과 범위는 조명 `power` / 에어컨 `power`, `temperature` 16~30, `fan` 1~4, `mode` 1~3 / 블라인드 `position` 0~100 / TV `power`, `volume` 0~100, `channel` 1~999 예요.
- 모르는 기기·항목, 범위 밖이거나 형식이 틀린 값은 그 항목만 건너뛰고 나머지는 반영해요(서버 응답은 없어요).
- `schema_version`이 `"1.0"`이 아니면 통째로 무시해요. 바뀐 게 없으면 상태 버전을 올리지 않아요.

**다른 담당이 할 일 (회의 결정 기준)**
- 웹(최미주): 장면 4, 5 버튼과 동작(귀가: 조명·에어컨 켜기, 블라인드 닫기, TV 그대로 / 기상: 조명 켜기, 블라인드 열기, TV 켜기, 에어컨 그대로), `state_sync`를 받아 화면 맞추기
- 앱(김진오): 장면 이름 표시. 보드가 시작한 명령도 보이게 하려면 `if (activeRequestId == null || requestId == activeRequestId)` 한 줄 수정
- 보드(김완진·신현규): STT 문장 정리(문장부호 제거, 숫자를 한글로)를 모델 입력 전에. 서버로는 `dsl` 필드로 그대로 전달
- 보드 <-> 백엔드 연결 방식(WebSocket / HTTP)은 보드 담당과 협의. 지금은 WebSocket `/board`로 구현

## 아직 팀 합의가 필요한 것
- 귀가 때 에어컨 온도·풍량, 수면 모드 에어컨 설정(웹은 25도·풍량 중), TV 채널 상한 999 확정
- 확인 요청의 문구와 앱 표시 방식 (지금 앱에는 "실행 실패"로 보임)
- 모든 기기는 같은 Wi-Fi에 연결돼야 하고, 백엔드 PC의 방화벽이 8765 포트를 막지 않아야 해요.
