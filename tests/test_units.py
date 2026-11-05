"""서버를 켜지 않아도 되는 단위 시험.  실행: python tests/test_units.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.dsl import parse_dsl          # noqa: E402
from app.messages import ro, success_message  # noqa: E402
from app.validation import validate_command   # noqa: E402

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
