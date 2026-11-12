"""FIVE HOME 백엔드 허브 (팀 테스트 서버와 같은 `websockets` 라이브러리만 사용).

보드 -> 백엔드 -> 웹 -> 백엔드 -> 앱/보드 순서로 메시지를 중계한다.
접속 경로:  /board (보드)   /web (Three.js 웹)   / 또는 /app (모바일 앱, 기존 테스트 서버와 동일 주소)
메시지 규격은 개발문서 4장(API01~API08) 기준이다.
실행:  python -m app.main
"""
import asyncio
import copy
import json
import logging
import os
from collections import OrderedDict
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import serve

from .dsl import parse_dsl
from .messages import DEVICE_NAMES, success_message
from .validation import clean_device_state, validate_command

HOST = "0.0.0.0"
PORT = 8765
SCHEMA_VERSION = "1.0"
APPLY_TIMEOUT_SEC = 5.0     # 웹이 이 시간 안에 결과를 안 주면 '적용 여부 미확인' 처리
DEMO_STEP_DELAY_SEC = 1.5   # 기존 앱 테스트 서버의 단계 연출 간격

CONFIRM_FUNCTION = "request_confirmation"
CONFIRM_MESSAGE = "잘 못 알아들었어요. 다시 말씀해 주세요."   # 팀 합의 전 임시 문구

# 결정 2: 기기 상태 파일. 서버를 껐다 켜도 마지막 상태를 이어받는다. ""(빈 문자열)로 두면 저장하지 않는다.
STATE_FILE = os.environ.get("FIVE_HOME_STATE_FILE", str(Path(__file__).resolve().parent.parent / "state.json"))
# 서버를 처음 켰을 때(저장된 상태가 없을 때) 쓰는 기본 상태. 웹 시뮬레이터가 처음 시작할 때의 상태와 같다.
# (웹 index.html의 state 초기값: 조명 꺼짐 / 에어컨 꺼짐 24도 풍량2 모드1 / 블라인드 100% / TV 꺼짐 볼륨20 채널1)
DEFAULT_DEVICE_STATE = {
    1: {"power": False},
    2: {"power": False, "temperature": 24, "fan": 2, "mode": 1},
    3: {"position": 100},
    4: {"power": False, "volume": 20, "channel": 1},
}
# 결정 4: 이 기능들은 값을 바꾸면 꺼져 있던 기기의 전원도 켠다 (에어컨 온도·풍량·모드, TV 볼륨·채널)
POWER_ON_FEATURES = {(2, 1), (2, 2), (2, 3), (4, 1), (4, 2)}

KNOWN_WEB_ERRORS = {"INVALID_COMMAND", "INVALID_ARGUMENT", "APPLY_FAILED", "PARTIAL_APPLY"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("five-home")


async def safe_send(ws, data):
    if ws is None:
        return False
    try:
        await ws.send(json.dumps(data, ensure_ascii=False))
        return True
    except Exception:
        return False


def parse_json(raw):
    try:
        msg = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return msg if isinstance(msg, dict) else None


class Pending:
    def __init__(self, command, recognized_text, origin="board"):
        self.command = command
        self.recognized_text = recognized_text
        self.origin = origin          # 요청을 보낸 쪽: "board"(/board 연결) 또는 "app"(/ 연결)
        self.timeout_task = None


class Hub:
    def __init__(self):
        self.board = None
        self.web = None
        self.apps = set()
        self.pending = {}                 # request_id -> Pending
        self.finished = OrderedDict()     # request_id -> 최종 상태 (중복 요청 방지용)
        self.device_state = copy.deepcopy(DEFAULT_DEVICE_STATE)   # object -> 최신 상태 (처음엔 기본값)
        self.state_version = 0

    # ---------- 기기 상태 저장 (결정 2, 4) ----------
    def load_state(self):
        if not STATE_FILE:
            return
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            self.state_version = int(data.get("state_version", 0))
            # 기본값 위에 저장된 값을 덮어쓴다 (파일에 없는 기기·항목은 기본값 유지)
            for k, v in data.get("devices", {}).items():
                if isinstance(v, dict):
                    self.device_state.setdefault(int(k), {}).update(v)
            log.info("저장된 기기 상태를 불러왔어요 (state_version=%d)", self.state_version)
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("상태 파일을 읽지 못해 빈 상태로 시작해요: %r", e)

    def save_state(self):
        if not STATE_FILE:
            return
        try:
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"state_version": self.state_version,
                           "devices": {str(k): v for k, v in self.device_state.items()}},
                          f, ensure_ascii=False, indent=2)
            os.replace(tmp, STATE_FILE)
        except OSError as e:
            log.warning("상태 파일을 저장하지 못했어요: %r", e)

    def state_payload(self):
        """웹이 (재)연결될 때 내려주는 최신 상태. 기록이 없는 기기는 기본 상태로 채워서 항상 4대 전부 보낸다."""
        return {
            "type": "state_sync",
            "schema_version": SCHEMA_VERSION,
            "state_version": self.state_version,
            "devices": {str(k): v for k, v in sorted(self.device_state.items())},
        }

    def record_state(self, command, results, success):
        """웹이 알려준 적용 결과를 기준 상태에 기록한다.
        값을 바꾸는 명령이면 전원도 켜진 것으로 기록하고, 직전에 꺼져 있던 기기 이름을 돌려준다."""
        obj, prev_power = None, None
        if success and command["function"] == "control_special_feature":
            a = command["arguments"]
            if (a["object"], a["type"]) in POWER_ON_FEATURES:
                obj = a["object"]
                prev_power = self.device_state.get(obj, {}).get("power")
        changed = False
        for r in results:
            if r["success"] and isinstance(r.get("state"), dict) and r["state"]:
                self.device_state.setdefault(r["object"], {}).update(r["state"])
                changed = True
        if obj is not None:
            if self.device_state.setdefault(obj, {}).get("power") is not True:
                changed = True
            self.device_state[obj]["power"] = True
        if changed:
            self.state_version += 1
            self.save_state()
        return DEVICE_NAMES[obj] if prev_power is False else None

    # ---------- 웹: state_report (웹 화면에서 버튼으로 직접 바꾼 기기 상태) ----------
    async def handle_state_report(self, msg):
        """웹이 직접 조작으로 바뀐 기기 상태를 알려주면 기준 저장소에 합친다.
        알 수 없는 기기·항목, 범위 밖 값은 건너뛴다. (웹의 state_sync 처리와 같은 방식)"""
        if msg.get("schema_version") != SCHEMA_VERSION:
            log.warning("schema_version이 다른 state_report 무시")
            return
        devices = msg.get("devices")
        if not isinstance(devices, dict):
            log.warning("devices가 없는 state_report 무시")
            return
        changed = False
        for key, state in devices.items():
            try:
                obj = int(key)
            except (TypeError, ValueError):
                continue
            clean = clean_device_state(obj, state)
            if not clean:
                continue
            current = self.device_state.setdefault(obj, {})
            if any(current.get(k) != v for k, v in clean.items()):
                changed = True
            current.update(clean)
        if changed:
            self.state_version += 1
            self.save_state()
            log.info("웹 직접 조작 반영 (state_version=%d)", self.state_version)

    # ---------- 앱으로 보내는 메시지 ----------
    def connection_payload(self):
        return {
            "type": "connection_update",
            "schema_version": SCHEMA_VERSION,
            "board_connected": self.board is not None,
            "web_connected": self.web is not None,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }

    async def broadcast_apps(self, data, include_board=True, exclude=None):
        """연결된 앱 모두에게 보낸다. 보드 앱(/board 연결)도 진행 상태를 받도록 기본으로 같이 보낸다.
        exclude: 이 연결에는 보내지 않는다(메시지를 보낸 당사자에게 되돌려주지 않을 때)."""
        for ws in list(self.apps):
            if ws is exclude:
                continue
            if not await safe_send(ws, data):
                self.apps.discard(ws)
        if include_board and self.board is not None and self.board is not exclude:
            await safe_send(self.board, data)

    async def broadcast_connection(self):
        await self.broadcast_apps(self.connection_payload())

    async def update_app(self, request_id, status, recognized_text="", message="", error_code=None):
        data = {
            "type": "command_update",
            "schema_version": SCHEMA_VERSION,
            "request_id": request_id,
            "status": status,
            "recognized_text": recognized_text,
            "message": message,
        }
        if error_code:
            data["error_code"] = error_code
        await self.broadcast_apps(data)

    # ---------- 요청 마무리 ----------
    def _remember(self, request_id, status):
        self.finished[request_id] = status
        while len(self.finished) > 1000:
            self.finished.popitem(last=False)

    def _drop_pending(self, request_id):
        p = self.pending.pop(request_id, None)
        if p and p.timeout_task and p.timeout_task is not asyncio.current_task():
            p.timeout_task.cancel()
        return p

    async def _fail_from(self, origin, *args):
        await self.fail(*args, origin=origin)

    async def fail(self, request_id, error_code, message, recognized_text="", origin="board"):
        p = self._drop_pending(request_id)
        if p:
            recognized_text = recognized_text or p.recognized_text
            origin = p.origin
        self._remember(request_id, error_code)
        log.warning("실패 %s %s", request_id, error_code)
        await self.update_app(request_id, "failed", recognized_text, message, error_code)
        if origin == "board":   # TTS 안내는 음성 요청을 보낸 보드에만
            await safe_send(self.board, {
                "type": "speak_result", "schema_version": SCHEMA_VERSION,
                "request_id": request_id, "message": message,
                "success": False, "error_code": error_code,
            })

    async def _timeout(self, request_id):
        await asyncio.sleep(APPLY_TIMEOUT_SEC)
        if request_id in self.pending:
            await self.fail(request_id, "TIMEOUT", "적용 여부를 확인하지 못했어요.")

    # ---------- 보드: stt_result (음성 인식 결과를 앱에 그대로 전달) ----------
    async def handle_stt_result(self, msg, sender=None):
        """보드가 STT 결과를 보내면, 내용을 바꾸지 않고 연결된 모든 앱에 그대로 전달한다.
        (보드와 앱이 정한 필드가 무엇이든 서버가 가공하지 않는다. 필수는 type과 문자열 recognized_text뿐)"""
        if not isinstance(msg.get("recognized_text"), str):
            log.warning("recognized_text가 문자열이 아닌 stt_result 무시")
            return
        if not isinstance(msg.get("request_id"), str):
            log.warning("request_id 없는 stt_result (그대로 전달은 해요)")
        log.info("STT 결과 전달: %s", msg["recognized_text"])
        await self.broadcast_apps(msg, include_board=False, exclude=sender)

    # ---------- 보드(또는 앱): command_request (API03) ----------
    async def handle_command_request(self, msg, origin="board"):
        request_id = msg.get("request_id")
        text = msg.get("recognized_text", "")
        if not isinstance(request_id, str) or not request_id:
            log.warning("request_id 없는 command_request 무시")
            return
        if not isinstance(text, str):
            text = ""
        if msg.get("schema_version") != SCHEMA_VERSION:
            await self._fail_from(origin, request_id, "INVALID_COMMAND", "지원하지 않는 규격 버전이에요.", text)
            return
        if request_id in self.pending or request_id in self.finished:
            # 이미 처리 중이거나 끝난 요청은 다시 실행하지 않는다
            if origin == "board":
                await safe_send(self.board, {
                    "type": "speak_result", "schema_version": SCHEMA_VERSION,
                    "request_id": request_id, "message": "이미 처리한 요청이에요.",
                    "success": False, "error_code": "DUPLICATE_REQUEST",
                })
            return

        log.info("명령 수신 %s %s", request_id, text)
        await self.update_app(request_id, "analyzing", text, "명령을 분석하고 있어요.")

        command = msg.get("command")
        if command is None and isinstance(msg.get("dsl"), str):
            # 보드가 모델 출력(DSL)을 그대로 보낸 경우: 서버가 JSON 명령으로 변환
            command = parse_dsl(msg["dsl"])
            if command is None:
                await self._fail_from(origin, request_id, "INVALID_COMMAND", "모델 출력 형식이 올바르지 않아요.", text)
                return
        if isinstance(command, dict) and command.get("function") == CONFIRM_FUNCTION:
            # 모델이 모호한 요청이라고 판단한 경우: 기기는 건드리지 않고 다시 말해 달라고만 안내
            args = command.get("arguments")
            confirm = args.get("confirm") if isinstance(args, dict) else None
            if set(command) == {"function", "arguments"} and set(args) == {"confirm"} \
                    and isinstance(confirm, int) and not isinstance(confirm, bool) and confirm == 1:
                await self._fail_from(origin, request_id, "NEED_CONFIRMATION", CONFIRM_MESSAGE, text)
            else:
                await self._fail_from(origin, request_id, "INVALID_ARGUMENT", "확인 요청 형식이 올바르지 않아요.", text)
            return
        error = validate_command(command)
        if error:
            await self._fail_from(origin, request_id, error[0], error[1], text)
            return
        if self.web is None:
            await self._fail_from(origin, request_id, "WEB_DISCONNECTED", "웹 시뮬레이터가 연결돼 있지 않아요.", text)
            return

        p = Pending(command, text, origin)
        self.pending[request_id] = p
        sent = await safe_send(self.web, {
            "type": "apply_command", "schema_version": SCHEMA_VERSION,
            "request_id": request_id, "command": command,
        })
        if not sent:
            await self._fail_from(origin, request_id, "WEB_DISCONNECTED", "웹 시뮬레이터에 전달하지 못했어요.", text)
            return
        await self.update_app(request_id, "applying", text, "기기에 적용하고 있어요.")
        p.timeout_task = asyncio.create_task(self._timeout(request_id))

    # ---------- 웹: apply_result (API05) ----------
    async def handle_apply_result(self, msg):
        request_id = msg.get("request_id")
        p = self.pending.get(request_id) if isinstance(request_id, str) else None
        if p is None:
            await safe_send(self.web, {"type": "error", "error_code": "UNKNOWN_REQUEST",
                                       "request_id": request_id})
            return

        results = msg.get("device_results")
        version = msg.get("state_version")
        valid = (
            isinstance(msg.get("success"), bool)
            and isinstance(results, list)
            and isinstance(version, int) and not isinstance(version, bool) and version >= 0
            and all(isinstance(r, dict) and isinstance(r.get("object"), int)
                    and isinstance(r.get("success"), bool) for r in results)
        )
        if not valid:
            await self.fail(request_id, "INVALID_RESULT", "웹의 적용 결과 형식이 올바르지 않아요.")
            return

        # 백엔드가 기기 상태의 기준 저장소. (웹의 state_version은 새로고침하면 0부터 다시 시작하므로
        # 순서 판단에 쓰지 않고, 백엔드가 받은 순서대로 자기 버전을 올린다.)
        turned_on = self.record_state(p.command, results, msg["success"])

        if msg["success"]:
            message = success_message(p.command)
            if turned_on:
                message += f" {turned_on}도 같이 켰어요."
            self._drop_pending(request_id)
            self._remember(request_id, "completed")
            log.info("완료 %s", request_id)
            await self.update_app(request_id, "completed", p.recognized_text, message)
            if p.origin == "board":
                await safe_send(self.board, {
                    "type": "speak_result", "schema_version": SCHEMA_VERSION,
                    "request_id": request_id, "message": message, "success": True,
                })
        else:
            any_ok = any(r["success"] for r in results)
            web_code = msg.get("error_code")
            if any_ok:
                code = "PARTIAL_APPLY"
            elif web_code in KNOWN_WEB_ERRORS:
                code = web_code            # 웹이 알려준 원인을 그대로 사용
            else:
                code = "APPLY_FAILED"
            log.warning("웹 적용 실패 %s: %s", request_id, msg.get("message"))
            text = "일부 기기만 적용됐어요." if any_ok else "적용하지 못했어요."
            await self.fail(request_id, code, text)

    # ---------- 연결 변화 ----------
    async def web_disconnected(self):
        for request_id in list(self.pending):
            await self.fail(request_id, "WEB_DISCONNECTED", "웹 연결이 끊겨 적용 여부를 확인하지 못했어요.")

    # ---------- 앱: demo_start (API01/02, 기존 앱 테스트 서버와 같은 동작) ----------
    async def run_demo(self, ws, request_id):
        steps = [
            ("listening", "", "[테스트] 음성을 기다리는 단계입니다."),
            ("analyzing", "에어컨 23도로 해줘", "[테스트] 명령을 분석하고 있어요."),
            ("applying", "에어컨 23도로 해줘", "[테스트] 에어컨 온도를 변경하는 단계입니다."),
            ("completed", "에어컨 23도로 해줘", "[테스트] 에어컨을 23도로 설정했어요."),
        ]
        for status, text, message in steps:
            await safe_send(ws, {
                "type": "command_update", "request_id": request_id,
                "status": status, "recognized_text": text, "message": message,
            })
            if status != "completed":
                await asyncio.sleep(DEMO_STEP_DELAY_SEC)


hub = Hub()


async def _replace(old):
    if old is not None:
        try:
            await old.close()
        except Exception:
            pass


async def handle_board(ws):
    old, hub.board = hub.board, ws
    await _replace(old)
    log.info("보드 연결")
    await hub.broadcast_connection()      # 앱들과 방금 접속한 보드 모두에게 현재 연결 상태를 알린다
    try:
        async for raw in ws:
            msg = parse_json(raw)
            if not msg:
                continue
            if msg.get("type") == "command_request":
                await hub.handle_command_request(msg)
            elif msg.get("type") == "stt_result":
                await hub.handle_stt_result(msg)
    except Exception as e:  # 연결 끊김 포함
        log.debug("보드 연결 종료: %r", e)
    finally:
        if hub.board is ws:
            hub.board = None
            log.info("보드 연결 끊김")
            await hub.broadcast_connection()


async def handle_web(ws):
    old, hub.web = hub.web, ws
    await _replace(old)
    log.info("웹 연결")
    await hub.broadcast_connection()
    await safe_send(ws, hub.state_payload())   # 결정 2: 연결되면 최신 기기 상태를 내려준다
    try:
        async for raw in ws:
            msg = parse_json(raw)
            if not msg:
                continue
            if msg.get("type") == "apply_result":
                await hub.handle_apply_result(msg)
            elif msg.get("type") == "state_report":
                await hub.handle_state_report(msg)
    except Exception as e:
        log.debug("웹 연결 종료: %r", e)
    finally:
        if hub.web is ws:
            hub.web = None
            log.info("웹 연결 끊김")
            await hub.web_disconnected()
            await hub.broadcast_connection()


async def handle_app(ws):
    hub.apps.add(ws)
    log.info("앱 연결 (현재 %d대)", len(hub.apps))
    await safe_send(ws, hub.connection_payload())
    try:
        async for raw in ws:
            msg = parse_json(raw)
            if not msg:
                continue
            kind = msg.get("type")
            if kind == "demo_start" and isinstance(msg.get("request_id"), str):
                asyncio.create_task(hub.run_demo(ws, msg["request_id"]))
            elif kind == "command_request":     # 앱(STT 탑재)이 / 경로로 요청을 보내도 같은 방식으로 처리
                await hub.handle_command_request(msg, origin="app")
            elif kind == "stt_result":
                await hub.handle_stt_result(msg, sender=ws)
    except Exception as e:
        log.debug("앱 연결 종료: %r", e)
    finally:
        hub.apps.discard(ws)
        log.info("앱 연결 종료")


async def handler(ws):
    path = ws.request.path.split("?")[0]
    if path == "/board":
        await handle_board(ws)
    elif path == "/web":
        await handle_web(ws)
    elif path in ("/", "/app"):
        await handle_app(ws)
    else:
        await ws.close(code=1008, reason="unknown path")


def process_request(connection, request):
    """브라우저에서 http://localhost:8765/health 로 서버 상태를 볼 수 있게 한다."""
    if request.path == "/health":
        body = json.dumps({
            "ok": True,
            "board_connected": hub.board is not None,
            "web_connected": hub.web is not None,
            "apps": len(hub.apps),
            "pending": len(hub.pending),
            "state_version": hub.state_version,
            "devices": hub.device_state,
        }) + "\n"
        return connection.respond(HTTPStatus.OK, body)
    return None


async def main():
    hub.load_state()
    async with serve(handler, HOST, PORT, process_request=process_request):
        log.info("FIVE HOME 백엔드 실행 중 / 포트 %d  (종료: Ctrl+C)", PORT)
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("서버 종료")
