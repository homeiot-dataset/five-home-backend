"""모델이 출력하는 DSL 문자열을 JSON 명령(command)으로 바꾼다.

  <five_0>(object=1, type=1)<five_end>              -> control_device
  <five_1>(object=2, type=1, value=23)<five_end>    -> control_special_feature
  <five_2>(scene=3)<five_end>                       -> run_scene
  <five_3>(confirm=1)<five_end>                     -> request_confirmation (모호한 요청, 기기를 제어하지 않음)

모델 출력은 코드로 실행하지 않고 정규식으로만 읽는다. 앞뒤에 설명 문구가 붙은 출력은 거부한다(엄격 모드).
형식이 맞지 않으면 None. 범위·조합 검사는 validation.validate_command가 따로 한다.
"""
import re

_P0 = re.compile(r"<five_0>\(object=(-?\d+), type=(-?\d+)\)<five_end>")
_P1 = re.compile(r"<five_1>\(object=(-?\d+), type=(-?\d+), value=(-?\d+)\)<five_end>")
_P2 = re.compile(r"<five_2>\(scene=(-?\d+)\)<five_end>")
_P3 = re.compile(r"<five_3>\(confirm=(-?\d+)\)<five_end>")


def parse_dsl(text):
    if not isinstance(text, str):
        return None
    s = text.strip()
    m = _P0.fullmatch(s)
    if m:
        obj, typ = map(int, m.groups())
        return {"function": "control_device", "arguments": {"object": obj, "type": typ}}
    m = _P1.fullmatch(s)
    if m:
        obj, typ, val = map(int, m.groups())
        return {"function": "control_special_feature", "arguments": {"object": obj, "type": typ, "value": val}}
    m = _P2.fullmatch(s)
    if m:
        return {"function": "run_scene", "arguments": {"scene": int(m.group(1))}}
    m = _P3.fullmatch(s)
    if m:
        return {"function": "request_confirmation", "arguments": {"confirm": int(m.group(1))}}
    return None
