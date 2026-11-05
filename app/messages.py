"""앱 화면/보드 TTS에 쓸 한국어 안내문 만들기."""

DEVICE_NAMES = {1: "조명", 2: "에어컨", 3: "블라인드", 4: "TV"}
# 을/를: 조명·에어컨은 받침이 있어 "을", 블라인드·TV(티비)는 받침이 없어 "를"
OBJECT_PARTICLES = {1: "을", 2: "을", 3: "를", 4: "를"}
SCENE_NAMES = {1: "외출", 2: "수면", 3: "영화", 4: "귀가", 5: "기상"}
FAN_NAMES = {1: "약", 2: "중", 3: "강", 4: "자동"}
MODE_NAMES = {1: "냉방", 2: "난방", 3: "제습"}


def ro(number):
    """숫자를 한글로 읽었을 때의 끝소리에 맞는 '로/으로'. (7 칠->로, 10 십->으로)"""
    if number % 10 == 0:                      # 0 영, 10 십, 100 백 ... 모두 받침이 있다
        return "으로"
    return "으로" if number % 10 in (3, 6) else "로"


def success_message(command):
    func, a = command["function"], command["arguments"]
    if func == "run_scene":
        return f"{SCENE_NAMES[a['scene']]} 모드를 실행했어요."
    obj = a["object"]
    name = DEVICE_NAMES[obj]
    particle = OBJECT_PARTICLES[obj]
    if func == "control_device":
        if obj == 3:
            return "블라인드를 열었어요." if a["type"] == 1 else "블라인드를 닫았어요."
        return f"{name}{particle} 켰어요." if a["type"] == 1 else f"{name}{particle} 껐어요."
    key = (obj, a["type"])
    v = a["value"]
    if key == (2, 1):
        return f"에어컨을 {v}도로 설정했어요."
    if key == (2, 2):
        return f"에어컨 풍량을 {FAN_NAMES[v]}으로 바꿨어요."
    if key == (2, 3):
        return f"에어컨을 {MODE_NAMES[v]} 모드로 바꿨어요."
    if key == (3, 1):
        return f"블라인드를 {v}%로 열었어요."
    if key == (4, 1):
        return f"TV 볼륨을 {v}{ro(v)} 맞췄어요."
    return f"TV 채널을 {v}번으로 바꿨어요."
