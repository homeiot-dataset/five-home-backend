"""자동 통합 시험. 서버를 켜둔 상태에서 `python tests/run_flow.py` 실행.
정상 / 검증 실패 / 웹 실패 / 웹 없음 / 중복 요청 / 타임아웃 / 웹 끊김을 한 번에 확인한다."""
import asyncio
import json
import uuid

import websockets

HOST = "ws://localhost:8765"
sys_results = []


def check(name, cond):
    sys_results.append(cond)
    print(("PASS " if cond else "FAIL ") + name)


async def recv_until(ws, pred, timeout=8):
    async def loop():
        while True:
            m = json.loads(await ws.recv())
            if pred(m):
                return m
    return await asyncio.wait_for(loop(), timeout)


def req(command, rid=None):
    return {"type": "command_request", "schema_version": "1.0", "request_id": rid or str(uuid.uuid4()),
            "recognized_text": "테스트", "command": command}


AC23 = {"function": "control_special_feature", "arguments": {"object": 2, "type": 1, "value": 23}}


async def web_responder(ws, mode="ok"):
    ver = 0
    async for raw in ws:
        m = json.loads(raw)
        if m.get("type") == "apply_command" and mode != "silent":
            ver += 1
            ok = mode == "ok"
            await ws.send(json.dumps({"type": "apply_result", "schema_version": "1.0",
                                      "request_id": m["request_id"], "success": ok, "state_version": ver,
                                      "device_results": [{"object": 2, "success": ok, "state": {"temperature": 23} if ok else {}}]}))


def health():
    import urllib.request
    with urllib.request.urlopen("http://localhost:8765/health", timeout=5) as r:
        return json.loads(r.read().decode())


def device_result(obj, state, ok=True):
    return {"object": obj, "success": ok, "state": state if ok else {}}


async def web_script(ws, replies):
    """apply_command가 올 때마다 replies에서 하나씩 꺼내 회신. 각 항목은 (device_results 리스트)."""
    ver = 0
    async for raw in ws:
        m = json.loads(raw)
        if m.get("type") == "apply_command" and replies:
            ver += 1
            await ws.send(json.dumps({"type": "apply_result", "schema_version": "1.0",
                                      "request_id": m["request_id"], "success": True,
                                      "state_version": ver, "device_results": replies.pop(0)}))


async def state_tests():
    # 귀가(4)/기상(5) 장면이 웹까지 전달되고 완료되는지
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        await recv_until(web, lambda m: m["type"] == "state_sync")
        seen = []

        async def collect():
            async for raw in web:
                m = json.loads(raw)
                if m.get("type") == "apply_command":
                    seen.append(m)
                    await web.send(json.dumps({"type": "apply_result", "schema_version": "1.0",
                                               "request_id": m["request_id"], "success": True, "state_version": 1,
                                               "device_results": [device_result(1, {"power": True})]}))
        task = asyncio.create_task(collect())
        for scene, name in ((4, "귀가"), (5, "기상")):
            await board.send(json.dumps(req({"function": "run_scene", "arguments": {"scene": scene}}, "")))
            m = await recv_until(app, lambda m: m.get("status") == "completed")
            check(f"{name} 모드(scene={scene}) 완료", name in m["message"] and seen[-1]["command"]["arguments"]["scene"] == scene)
        task.cancel()

    # TV를 끈 상태에서 볼륨을 바꾸면 전원도 켜지고, 안내 문구에 알려주는지
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        await recv_until(web, lambda m: m["type"] == "state_sync")
        replies = [[device_result(4, {"power": False})],                          # TV 끄기 결과
                   [device_result(4, {"volume": 30})]]                            # 볼륨 30 (웹이 power를 안 보내도)
        task = asyncio.create_task(web_script(web, replies))
        await board.send(json.dumps(req({"function": "control_device", "arguments": {"object": 4, "type": 2}}, "")))
        await recv_until(app, lambda m: m.get("status") == "completed")
        await board.send(json.dumps(req({"function": "control_special_feature",
                                         "arguments": {"object": 4, "type": 1, "value": 30}}, "")))
        m = await recv_until(app, lambda m: m.get("status") == "completed")
        check("꺼진 TV의 볼륨을 바꾸면 'TV도 같이 켰어요' 안내", m["message"] == "TV 볼륨을 30으로 맞췄어요. TV도 같이 켰어요.")
        st = health()["devices"].get("4", {})
        check("서버가 TV를 전원 켜짐, 볼륨 30으로 기록", st.get("power") is True and st.get("volume") == 30)

        # 켜져 있는 TV는 추가 안내 없음
        replies.append([device_result(4, {"volume": 40})])
        await board.send(json.dumps(req({"function": "control_special_feature",
                                         "arguments": {"object": 4, "type": 1, "value": 40}}, "")))
        m = await recv_until(app, lambda m: m.get("status") == "completed" and "40" in m["message"])
        check("이미 켜진 TV는 추가 안내 없음", "같이 켰어요" not in m["message"])
        task.cancel()

    # 웹이 새로고침(재연결)되면 서버가 최신 상태를 내려주는지 (웹 쪽 state_version이 0부터 다시 시작해도 무관)
    async with websockets.connect(HOST + "/web") as web:
        sync = await recv_until(web, lambda m: m["type"] == "state_sync")
        tv = sync["devices"].get("4", {})
        check("웹 재연결 시 state_sync로 최신 상태 전달", tv.get("power") is True and tv.get("volume") == 40
              and sync["state_version"] >= 1)
        check("state_sync에 기기 4대가 항상 들어 있음 (기본 상태 포함)", set(sync["devices"]) == {"1", "2", "3", "4"})


async def stt_tests():
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board:
        stt = {"type": "stt_result", "schema_version": "1.0", "request_id": str(uuid.uuid4()),
               "recognized_text": "에어컨 이십삼도로 해줘", "extra_field": {"confidence": 0.93}}
        await board.send(json.dumps(stt, ensure_ascii=False))
        m = await recv_until(app, lambda m: m.get("type") == "stt_result")
        check("보드의 stt_result를 앱에 그대로 전달 (추가 필드도 보존)", m == stt)

        # recognized_text가 없는 잘못된 메시지는 전달하지 않고, 뒤이은 정상 메시지는 정상 전달
        await board.send(json.dumps({"type": "stt_result", "request_id": "bad"}))
        good = {"type": "stt_result", "request_id": "ok-1", "recognized_text": ""}
        await board.send(json.dumps(good))
        m = await recv_until(app, lambda m: m.get("type") == "stt_result")
        check("recognized_text 없는 stt_result는 전달하지 않음 (빈 문자열은 전달)", m == good)

    # 앱이 여러 대여도 모두 받는지
    async with websockets.connect(HOST + "/") as app1, websockets.connect(HOST + "/") as app2, \
            websockets.connect(HOST + "/board") as board:
        stt = {"type": "stt_result", "request_id": "multi", "recognized_text": "불 켜"}
        await board.send(json.dumps(stt, ensure_ascii=False))
        m1 = await recv_until(app1, lambda m: m.get("type") == "stt_result")
        m2 = await recv_until(app2, lambda m: m.get("type") == "stt_result")
        check("앱 2대 모두 stt_result 수신", m1 == stt and m2 == stt)


async def report_tests():
    """웹이 직접 조작을 state_report로 알리면 서버 기록(/health)이 바뀌고, 안내 문구에 반영되는지"""
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        await recv_until(web, lambda m: m["type"] == "state_sync")
        replies = []
        task = asyncio.create_task(web_script(web, replies))

        # 웹에서 TV를 끈 상태로 직접 조작 -> 서버가 기록
        await web.send(json.dumps({"type": "state_report", "schema_version": "1.0",
                                   "devices": {"4": {"power": False}, "2": {"power": True, "temperature": 26}}}))
        await asyncio.sleep(0.5)
        h = health()["devices"]
        check("웹 직접 조작(state_report)이 서버 기록에 반영", h["4"]["power"] is False and h["2"]["power"] is True
              and h["2"]["temperature"] == 26)

        # 에어컨은 웹에서 이미 켜둔 상태 -> 켬 안내 없음 / TV는 꺼둔 상태 -> 켬 안내 있음
        replies.append([device_result(2, {"temperature": 28})])
        await board.send(json.dumps(req({"function": "control_special_feature",
                                         "arguments": {"object": 2, "type": 1, "value": 28}}, "")))
        m = await recv_until(app, lambda m: m.get("status") == "completed" and "28" in m["message"])
        check("웹에서 켜둔 에어컨은 '같이 켰어요' 안내 없음", "같이 켰어요" not in m["message"])

        replies.append([device_result(4, {"volume": 25})])
        await board.send(json.dumps(req({"function": "control_special_feature",
                                         "arguments": {"object": 4, "type": 1, "value": 25}}, "")))
        m = await recv_until(app, lambda m: m.get("status") == "completed" and "25" in m["message"])
        check("웹에서 꺼둔 TV는 '같이 켰어요' 안내 있음", "TV도 같이 켰어요" in m["message"])

        # 잘못된 값은 버려지고 기록이 오염되지 않음
        before = health()["devices"]["4"]
        await web.send(json.dumps({"type": "state_report", "schema_version": "1.0",
                                   "devices": {"4": {"volume": 9999, "channel": "7", "power": 1}}}))
        await asyncio.sleep(0.4)
        check("범위 밖·형식이 틀린 state_report는 기록을 바꾸지 않음", health()["devices"]["4"] == before)
        task.cancel()


async def main():
    # 1) 웹 없음
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board:
        await recv_until(app, lambda m: m["type"] == "connection_update")
        await board.send(json.dumps(req(AC23)))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("웹 없으면 WEB_DISCONNECTED", m.get("error_code") == "WEB_DISCONNECTED")

    # 2) 정상 흐름 + 검증 실패 + 중복 + 상태 저장
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        task = asyncio.create_task(web_responder(web, "ok"))
        rid = str(uuid.uuid4())
        await board.send(json.dumps(req(AC23, rid)))
        m = await recv_until(app, lambda m: m.get("status") == "completed")
        check("정상: 앱이 completed 수신", m["request_id"] == rid and "23도" in m["message"])
        s = await recv_until(board, lambda m: m["type"] == "speak_result")
        check("정상: 보드가 speak_result(success) 수신", s["success"] is True)

        await board.send(json.dumps(req(AC23, rid)))
        s = await recv_until(board, lambda m: m["type"] == "speak_result")
        check("같은 request_id 재전송은 DUPLICATE_REQUEST", s.get("error_code") == "DUPLICATE_REQUEST")

        bad = {"function": "control_special_feature", "arguments": {"object": 2, "type": 1, "value": 99}}
        await board.send(json.dumps(req(bad)))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("온도 99는 INVALID_ARGUMENT", m.get("error_code") == "INVALID_ARGUMENT")

        evil = {"function": "os.system", "arguments": {"cmd": "ls"}}
        await board.send(json.dumps(req(evil)))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("허용 안 된 함수는 INVALID_COMMAND", m.get("error_code") == "INVALID_COMMAND")

        dsl_req = {"type": "command_request", "schema_version": "1.0", "request_id": str(uuid.uuid4()),
                   "recognized_text": "에어컨 23도로 해줘",
                   "dsl": "<five_1>(object=2, type=1, value=23)<five_end>"}
        await board.send(json.dumps(dsl_req))
        m = await recv_until(app, lambda m: m.get("status") == "completed")
        check("보드가 DSL 문자열만 보내도 처리", "23도" in m["message"])

        dsl_bad = dict(dsl_req, request_id=str(uuid.uuid4()),
                       dsl="네, 켤게요. <five_0>(object=1, type=1)<five_end>")
        await board.send(json.dumps(dsl_bad))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("DSL에 설명 문구가 붙으면 INVALID_COMMAND", m.get("error_code") == "INVALID_COMMAND")

        confirm_req = dict(dsl_req, request_id=str(uuid.uuid4()), dsl="<five_3>(confirm=1)<five_end>")
        await board.send(json.dumps(confirm_req))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        s = await recv_until(board, lambda m: m["type"] == "speak_result" and m["request_id"] == confirm_req["request_id"])
        check("확인 요청(five_3)은 NEED_CONFIRMATION + 안내 문구", m.get("error_code") == "NEED_CONFIRMATION"
              and "다시 말씀" in s["message"])

        tv_req = req({"function": "control_device", "arguments": {"object": 4, "type": 1}}, None)
        await board.send(json.dumps(tv_req))
        m = await recv_until(app, lambda m: m.get("status") == "completed" and m["request_id"] == tv_req["request_id"])
        check("TV 켜기 안내 문구는 'TV를'", m["message"] == "TV를 켰어요.")
        task.cancel()

    # 3) 웹이 실패 회신
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        task = asyncio.create_task(web_responder(web, "fail"))
        await board.send(json.dumps(req(AC23)))
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("웹 실패 회신은 APPLY_FAILED", m.get("error_code") == "APPLY_FAILED")
        task.cancel()

    # 4) 웹이 답이 없음 -> 타임아웃
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board, \
            websockets.connect(HOST + "/web") as web:
        task = asyncio.create_task(web_responder(web, "silent"))
        await board.send(json.dumps(req(AC23)))
        m = await recv_until(app, lambda m: m.get("status") == "failed", timeout=10)
        check("웹 무응답은 TIMEOUT", m.get("error_code") == "TIMEOUT")
        task.cancel()

    # 5) 요청 처리 중 웹 끊김
    async with websockets.connect(HOST + "/") as app, websockets.connect(HOST + "/board") as board:
        web = await websockets.connect(HOST + "/web")
        task = asyncio.create_task(web_responder(web, "silent"))
        await board.send(json.dumps(req(AC23)))
        await recv_until(app, lambda m: m.get("status") == "applying")
        task.cancel()
        await web.close()
        m = await recv_until(app, lambda m: m.get("status") == "failed")
        check("처리 중 웹 끊김은 WEB_DISCONNECTED", m.get("error_code") == "WEB_DISCONNECTED")

    # 6) 기존 앱 데모(API01/02)
    async with websockets.connect(HOST + "/") as app:
        rid = str(uuid.uuid4())
        await app.send(json.dumps({"type": "demo_start", "request_id": rid}))
        m = await recv_until(app, lambda m: m.get("status") == "completed", timeout=10)
        check("demo_start -> completed (기존 앱 호환)", m["request_id"] == rid)

    await state_tests()
    await stt_tests()
    await report_tests()

    print(f"\n{sum(sys_results)}/{len(sys_results)} 통과")


asyncio.run(main())
