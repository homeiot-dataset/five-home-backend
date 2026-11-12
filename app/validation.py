"""명령 검증 (개발문서 4.3절 'DSL 파싱과 명령 변환 설계' 기준).

모델/보드/네트워크 입력은 믿지 않고, 허용된 함수·키·정수 범위만 통과시킨다.
통과하면 None, 실패하면 (error_code, 설명) 을 돌려준다.
"""

ALLOWED_FUNCTIONS = {"control_device", "control_special_feature", "run_scene"}

# control_device: object 1=조명 2=에어컨 3=블라인드 4=TV, type 1/2 (ON/OFF 또는 열기/닫기)
DEVICE_OBJECTS = {1, 2, 3, 4}
DEVICE_TYPES = {1, 2}

# control_special_feature: (object, type) -> (최소, 최대)
SPECIAL_RANGES = {
    (2, 1): (16, 30),   # 에어컨 온도
    (2, 2): (1, 4),     # 풍량 1약 2중 3강 4자동
    (2, 3): (1, 3),     # 운전모드 1냉방 2난방 3제습
    (3, 1): (0, 100),   # 블라인드 개방률
    (4, 1): (0, 100),   # TV 볼륨
    (4, 2): (1, 999),   # TV 채널 (상한 999는 팀 확정 필요)
}

SCENES = {1, 2, 3, 4, 5}  # 외출 / 수면 / 영화 / 귀가 / 기상 (11-05 회의에서 4, 5 추가 결정)

_EXPECTED_KEYS = {
    "control_device": {"object", "type"},
    "control_special_feature": {"object", "type", "value"},
    "run_scene": {"scene"},
}


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def validate_command(command):
    if not isinstance(command, dict) or set(command.keys()) != {"function", "arguments"}:
        return "INVALID_COMMAND", "command는 function과 arguments만 가져야 해요."

    func = command["function"]
    args = command["arguments"]

    if func not in ALLOWED_FUNCTIONS:
        return "INVALID_COMMAND", f"허용되지 않은 함수예요: {func}"

    if not isinstance(args, dict) or set(args.keys()) != _EXPECTED_KEYS[func]:
        return "INVALID_ARGUMENT", "인자 키가 누락됐거나 추가됐어요."

    if not all(_is_int(v) for v in args.values()):
        return "INVALID_ARGUMENT", "모든 인자는 정수여야 해요."

    if func == "control_device":
        if args["object"] not in DEVICE_OBJECTS or args["type"] not in DEVICE_TYPES:
            return "INVALID_ARGUMENT", "지원하지 않는 기기 또는 type이에요."
    elif func == "control_special_feature":
        rng = SPECIAL_RANGES.get((args["object"], args["type"]))
        if rng is None:
            return "INVALID_ARGUMENT", "지원하지 않는 기기/기능 조합이에요."
        if not rng[0] <= args["value"] <= rng[1]:
            return "INVALID_ARGUMENT", f"값은 {rng[0]}~{rng[1]} 사이여야 해요."
    else:  # run_scene
        if args["scene"] not in SCENES:
            return "INVALID_ARGUMENT", "지원하지 않는 장면이에요."

    return None


# 웹이 알려주는 기기 상태(state_report)에서 허용하는 항목. None은 true/false(전원), 튜플은 정수 범위.
# 범위는 위의 SPECIAL_RANGES에서 가져와서 명령 검증과 어긋나지 않게 한다.
STATE_FIELDS = {
    1: {"power": None},
    2: {"power": None, "temperature": SPECIAL_RANGES[(2, 1)], "fan": SPECIAL_RANGES[(2, 2)],
        "mode": SPECIAL_RANGES[(2, 3)]},
    3: {"position": SPECIAL_RANGES[(3, 1)]},
    4: {"power": None, "volume": SPECIAL_RANGES[(4, 1)], "channel": SPECIAL_RANGES[(4, 2)]},
}


def clean_device_state(obj, state):
    """알 수 없는 기기·항목, 형식이 틀리거나 범위 밖인 값은 버리고, 통과한 항목만 돌려준다."""
    fields = STATE_FIELDS.get(obj)
    if fields is None or not isinstance(state, dict):
        return {}
    out = {}
    for key, value in state.items():
        if key not in fields:
            continue
        rng = fields[key]
        if rng is None:
            if isinstance(value, bool):
                out[key] = value
        elif _is_int(value) and rng[0] <= value <= rng[1]:
            out[key] = value
    return out
