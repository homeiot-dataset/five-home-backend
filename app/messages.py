"""앱 화면/보드 TTS에 쓸 한국어 안내문 만들기."""

DEVICE_NAMES = {1: "조명", 2: "에어컨", 3: "블라인드", 4: "TV"}
SCENE_NAMES = {1: "외출", 2: "수면", 3: "영화"}
FAN_NAMES = {1: "약", 2: "중", 3: "강", 4: "자동"}
MODE_NAMES = {1: "냉방", 2: "난방", 3: "제습"}


def success_message(command):
    func, a = command["function"], command["arguments"]
    if func == "run_scene":
        return f"{SCENE_NAMES[a['scene']]} 모드를 실행했어요."
    name = DEVICE_NAMES[a["object"]]
    if func == "control_device":
        if a["object"] == 3:
            return "블라인드를 열었어요." if a["type"] == 1 else "블라인드를 닫았어요."
        return f"{name}을 켰어요." if a["type"] == 1 else f"{name}을 껐어요."
    key = (a["object"], a["type"])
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
        return f"TV 볼륨을 {v}으로 맞췄어요."
    return f"TV 채널을 {v}번으로 바꿨어요."
