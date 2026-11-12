"""서버를 켜지 않아도 되는 단위 시험.  실행: python tests/test_units.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["FIVE_HOME_STATE_FILE"] = ""   # 단위 시험이 진짜 state.json을 덮어쓰지 않도록 저장을 끈다

from app.dsl import parse_dsl          # noqa: E402
from app.messages import ro, success_message  # noqa: E402
from app.validation import clean_device_state, validate_command   # noqa: E402

fails = 0


def check(name, cond):
    global fails
    fails += 0 if cond else 1
    print(("PASS " if cond else "FAIL ") + name)


def dev(obj, typ):
    return {"function": "control_device", "arguments": {"object": obj, "type": typ}}


def special(obj, typ, val):
    return {"function": "control_special_feature", "arguments": {"object": obj, "type": typ, "value": val}}


# 조사
check("TV를 켰어요", success_message(dev(4, 1)) == "TV를 켰어요.")
check("TV를 껐어요", success_message(dev(4, 2)) == "TV를 껐어요.")
check("조명을 켰어요", success_message(dev(1, 1)) == "조명을 켰어요.")
check("에어컨을 껐어요", success_message(dev(2, 2)) == "에어컨을 껐어요.")
check("블라인드를 열었어요", success_message(dev(3, 1)) == "블라인드를 열었어요.")
check("볼륨 7 -> 7로", success_message(special(4, 1, 7)) == "TV 볼륨을 7로 맞췄어요.")
check("볼륨 30 -> 30으로", success_message(special(4, 1, 30)) == "TV 볼륨을 30으로 맞췄어요.")
check("볼륨 35 -> 35로 / 36 -> 36으로", ro(35) == "로" and ro(36) == "으로")
check("볼륨 0, 100 -> 으로", ro(0) == "으로" and ro(100) == "으로")

# 장면 4, 5 (11-05 회의 결정)
check("귀가 모드 문구", success_message({"function": "run_scene", "arguments": {"scene": 4}}) == "귀가 모드를 실행했어요.")
check("기상 모드 문구", success_message({"function": "run_scene", "arguments": {"scene": 5}}) == "기상 모드를 실행했어요.")
check("장면 4, 5는 검증 통과", all(validate_command({"function": "run_scene", "arguments": {"scene": n}}) is None for n in (1, 2, 3, 4, 5)))
check("장면 0, 6은 거부", all(validate_command({"function": "run_scene", "arguments": {"scene": n}})[0] == "INVALID_ARGUMENT" for n in (0, 6)))
check("DSL 귀가", parse_dsl("<five_2>(scene=4)<five_end>")["arguments"] == {"scene": 4})

# 처음 켰을 때(기록 없음) 기본 상태: 꺼져 있던 기기를 켜면 안내가 붙어야 함
from app.main import Hub  # noqa: E402

h = Hub()
check("기본 상태: 4대 모두 있음", set(h.device_state) == {1, 2, 3, 4})
check("기본 상태: 에어컨 꺼짐 24도", h.device_state[2] == {"power": False, "temperature": 24, "fan": 2, "mode": 1})
check("기본 상태: TV 꺼짐 볼륨20 채널1", h.device_state[4] == {"power": False, "volume": 20, "channel": 1})
check("처음 에어컨 23도 -> 에어컨도 같이 켠 것으로 처리",
      h.record_state(special(2, 1, 23), [{"object": 2, "success": True, "state": {"temperature": 23}}], True) == "에어컨")
check("그 뒤에는 에어컨이 켜진 상태", h.device_state[2]["power"] is True and h.device_state[2]["temperature"] == 23)
check("한 번 켜진 뒤 다시 바꾸면 안내 없음",
      h.record_state(special(2, 1, 25), [{"object": 2, "success": True, "state": {"temperature": 25}}], True) is None)
check("state_sync는 항상 4대 전부", set(Hub().state_payload()["devices"]) == {"1", "2", "3", "4"})
h2 = Hub()
check("전원 개념 없는 블라인드 값 변경은 켬 안내 없음",
      h2.record_state(special(3, 1, 50), [{"object": 3, "success": True, "state": {"position": 50}}], True) is None)

# 웹 직접 조작(state_report) 반영
import asyncio  # noqa: E402

hr = Hub()
asyncio.run(hr.handle_state_report({"type": "state_report", "schema_version": "1.0", "devices": {
    "1": {"power": True},
    "2": {"power": True, "temperature": 23, "unknown": 1},
    "4": {"volume": 999, "power": "yes", "channel": 7},
    "9": {"power": True}, "x": {"power": True}}}))
check("state_report: 조명 켜짐 반영", hr.device_state[1]["power"] is True)
check("state_report: 에어컨 켜짐·23도 반영, 모르는 항목은 버림",
      hr.device_state[2] == {"power": True, "temperature": 23, "fan": 2, "mode": 1})
check("state_report: TV 범위 밖 볼륨·잘못된 전원값은 버리고 채널만 반영",
      hr.device_state[4] == {"power": False, "volume": 20, "channel": 7})
check("state_report: 없는 기기(9)·잘못된 키(x)는 무시", set(hr.device_state) == {1, 2, 3, 4})
v = hr.state_version
asyncio.run(hr.handle_state_report({"type": "state_report", "schema_version": "1.0", "devices": {"1": {"power": True}}}))
check("state_report: 같은 상태를 또 보내면 버전을 올리지 않음", hr.state_version == v and v >= 1)
asyncio.run(hr.handle_state_report({"type": "state_report", "schema_version": "9.9", "devices": {"1": {"power": False}}}))
check("state_report: schema_version이 다르면 무시", hr.device_state[1]["power"] is True)
check("clean_device_state: 불리언·정수 구분", clean_device_state(2, {"power": 1, "fan": True, "mode": 3}) == {"mode": 3})
# 수동으로 켠 에어컨은 '같이 켰어요' 안내가 붙지 않아야 함
check("웹에서 수동으로 켜둔 에어컨에 23도 -> 켬 안내 없음",
      hr.record_state(special(2, 1, 28), [{"object": 2, "success": True, "state": {"temperature": 28}}], True) is None)

# DSL
check("DSL five_0", parse_dsl("<five_0>(object=1, type=1)<five_end>") == dev(1, 1))
check("DSL five_1", parse_dsl("<five_1>(object=2, type=1, value=23)<five_end>") == special(2, 1, 23))
check("DSL five_2", parse_dsl("<five_2>(scene=3)<five_end>")["arguments"] == {"scene": 3})
check("DSL five_3 확인 요청", parse_dsl("<five_3>(confirm=1)<five_end>")
      == {"function": "request_confirmation", "arguments": {"confirm": 1}})
check("DSL 앞뒤 설명문구는 거부", parse_dsl("네. <five_0>(object=1, type=1)<five_end>") is None)
check("DSL 음수는 파싱되고 검증에서 거부",
      validate_command(parse_dsl("<five_0>(object=-1, type=1)<five_end>"))[0] == "INVALID_ARGUMENT")

print(f"\n{'모두 통과' if fails == 0 else str(fails) + '개 실패'}")
sys.exit(1 if fails else 0)
