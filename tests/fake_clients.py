"""가짜 앱/웹/보드. 다른 팀원 파트가 없어도 혼자 전체 흐름을 시험할 수 있다.

사용법 (서버를 먼저 켜둔 상태에서, 터미널을 3개 열어서):
  python tests/fake_clients.py app                      # 앱처럼 접속해서 받은 메시지 출력
  python tests/fake_clients.py web                      # 웹처럼 접속해서 적용 요청에 성공 회신
  python tests/fake_clients.py web --mode fail          # 항상 적용 실패 회신
  python tests/fake_clients.py web --mode silent        # 아무 회신도 안 함 (타임아웃 시험)
  python tests/fake_clients.py board ac 23              # 보드처럼 '에어컨 23도' 명령 전송
  python tests/fake_clients.py board light on
  python tests/fake_clients.py board scene 3            # 영화 모드
  python tests/fake_clients.py board bad                # 일부러 범위 밖 값(검증 시험)
  python tests/fake_clients.py board dsl "<five_1>(object=2, type=1, value=23)<five_end>"   # DSL 원문 그대로 전송
  python tests/fake_clients.py board dsl "<five_3>(confirm=1)<five_end>"                     # 확인 요청 출력 시험
  python tests/fake_clients.py board stt "에어컨 이십삼도로 해줘"                              # 음성 인식 결과(stt_result)만 전송
"""
import argparse
import asyncio
import json
import uuid

import websockets

HOST = "ws://localhost:8765"


def build_command(kind, value):
    if kind == "light":
        return {"function": "control_device", "arguments": {"object": 1, "type": 1 if value == "on" else 2}}
    if kind == "ac":
        return {"function": "control_special_feature", "arguments": {"object": 2, "type": 1, "value": int(value)}}
    if kind == "blind":
        return {"function": "control_special_feature", "arguments": {"object": 3, "type": 1, "value": int(value)}}
    if kind == "scene":
        return {"function": "run_scene", "arguments": {"scene": int(value)}}
    if kind == "bad":
        return {"function": "control_special_feature", "arguments": {"object": 2, "type": 1, "value": 99}}
    raise SystemExit("kind는 light / ac / blind / scene / bad 중 하나")


def make_device_results(command):
    f, a = command["function"], command["arguments"]
    if f == "run_scene":
        table = {
            1: [(1, {"power": False}), (2, {"power": False}), (4, {"power": False}), (3, {"position": 0})],
            2: [(1, {"power": False}), (4, {"power": False}), (3, {"position": 0}), (2, {"power": True})],
            3: [(4, {"power": True}), (3, {"position": 0}), (1, {"power": False})],
            # 귀가: 조명·에어컨 켜기, 블라인드 닫기, TV 그대로 / 기상: 조명 켜기, 블라인드 열기, TV 켜기, 에어컨 그대로
            4: [(1, {"power": True}), (2, {"power": True}), (3, {"position": 0})],
            5: [(1, {"power": True}), (3, {"position": 100}), (4, {"power": True})],
        }
        return [{"object": o, "success": True, "state": s} for o, s in table[a["scene"]]]
    if f == "control_device":
        key = "position" if a["object"] == 3 else "power"
        val = (0 if a["type"] == 2 else 100) if a["object"] == 3 else a["type"] == 1
        return [{"object": a["object"], "success": True, "state": {key: val}}]
    names = {(2, 1): "temperature", (2, 2): "fan", (2, 3): "mode", (3, 1): "position", (4, 1): "volume", (4, 2): "channel"}
    state = {names[(a["object"], a["type"])]: a["value"]}
    if (a["object"], a["type"]) in {(2, 1), (2, 2), (2, 3), (4, 1), (4, 2)}:
        state["power"] = True          # 웹 SPECIAL_TURNS_ON: 값을 바꾸면 전원도 켬
    return [{"object": a["object"], "success": True, "state": state}]


async def run_app():
    async with websockets.connect(HOST + "/") as ws:
        print("[앱] 접속됨. Ctrl+C로 종료")
        if args.demo:
            await ws.send(json.dumps({"type": "demo_start", "request_id": str(uuid.uuid4())}))
        async for raw in ws:
            print("[앱 수신]", raw)


async def run_web():
    version = 0
    async with websockets.connect(HOST + "/web") as ws:
        print(f"[웹] 접속됨 (mode={args.mode}). Ctrl+C로 종료")
        async for raw in ws:
            msg = json.loads(raw)
            print("[웹 수신]", raw)
            if msg.get("type") == "state_sync":
                print("[웹] 서버가 알려준 최신 기기 상태:", json.dumps(msg["devices"], ensure_ascii=False))
                continue
            if msg.get("type") != "apply_command" or args.mode == "silent":
                continue
            version += 1
            results = make_device_results(msg["command"])
            ok = args.mode == "ok"
            if not ok:
                results = [dict(r, success=False, state={}) for r in results]
            reply = {"type": "apply_result", "schema_version": "1.0", "request_id": msg["request_id"],
                     "success": ok, "state_version": version, "device_results": results}
            await ws.send(json.dumps(reply))
            print("[웹 송신]", json.dumps(reply, ensure_ascii=False))


async def run_board():
    if args.kind == "stt":
        async with websockets.connect(HOST + "/board") as ws:
            stt = {"type": "stt_result", "schema_version": "1.0", "request_id": str(uuid.uuid4()),
                   "recognized_text": args.value}
            await ws.send(json.dumps(stt, ensure_ascii=False))
            print("[보드 송신]", json.dumps(stt, ensure_ascii=False))
            await asyncio.sleep(0.5)
        return
    async with websockets.connect(HOST + "/board") as ws:
        request = {"type": "command_request", "schema_version": "1.0", "request_id": str(uuid.uuid4()),
                   "recognized_text": args.text}
        if args.kind == "dsl":
            request["dsl"] = args.value
        else:
            request["command"] = build_command(args.kind, args.value)
        await ws.send(json.dumps(request))
        print("[보드 송신]", json.dumps(request, ensure_ascii=False))
        async def wait_speak():
            async for raw in ws:
                print("[보드 수신]", raw)
                if json.loads(raw).get("type") == "speak_result":
                    return
        try:
            await asyncio.wait_for(wait_speak(), 8)
        except asyncio.TimeoutError:
            print("[보드] speak_result를 받지 못했어요")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="role", required=True)
    pa = sub.add_parser("app"); pa.add_argument("--demo", action="store_true")
    pw = sub.add_parser("web"); pw.add_argument("--mode", choices=["ok", "fail", "silent"], default="ok")
    pb = sub.add_parser("board")
    pb.add_argument("kind"); pb.add_argument("value", nargs="?", default="on")
    pb.add_argument("--text", default="(테스트 문장)")
    args = p.parse_args()
    try:
        asyncio.run({"app": run_app, "web": run_web, "board": run_board}[args.role]())
    except KeyboardInterrupt:
        pass
