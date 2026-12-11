"""펌웨어 버전에 따른 설정 키 변환.

스튜디오 cfg 파일 대부분은 펌웨어 263(0x0107)~268(0x010c) 시절에 쓰였다.
최신 펌웨어에서는 일부 키 이름이 바뀌거나 단위가 바뀌었기 때문에, 옛 값을 그대로 쓰면
  - 없는 키 → 기기가 거부 (moteus_tool --write-config 는 조용히 넘어감)
  - 단위가 바뀐 키 → 값은 들어가지만 동작이 달라짐
이 생긴다. 여기서는 mjbots 의 moteus_tool FirmwareUpgrade 규칙 중
스튜디오 cfg 에 실제로 나오는 키만 같은 공식으로 옮긴다.

각 cfg 파일 머리에  # conf-version: 0x010c  처럼 적으면 그 버전 기준으로 해석한다.
적지 않으면 프로파일의 conf_version(기본 0x0107 = 263)을 쓴다.
"""
from __future__ import annotations

import re
from collections import OrderedDict

VERSION_RE = re.compile(r"#\s*conf-version:\s*(0x[0-9a-fA-F]+|\d+)")
DEFAULT_CONF_VERSION = 0x0107


def header_version(text: str) -> int | None:
    m = VERSION_RE.search(text)
    if not m:
        return None
    v = m.group(1)
    return int(v, 16) if v.lower().startswith("0x") else int(v)


def _f(x: str) -> float:
    return float(x)


def _num(x: float) -> str:
    return f"{x:.6g}"


def translate(values: "OrderedDict[str, str]", old: int, new: int | None) -> tuple["OrderedDict[str, str]", list[str]]:
    """old 버전 기준 값을 new 버전 기기에 맞게. (값, 변환 메모) 반환. new 가 None 이면 그대로."""
    notes: list[str] = []
    if new is None or new <= old:
        return OrderedDict(values), notes
    v = OrderedDict(values)

    def rename(old_key, new_key, value):
        items = list(v.items())
        idx = [k for k, _ in items].index(old_key)
        items[idx] = (new_key, value)
        v.clear()
        v.update(items)

    # 0x010a: max_power_W 가 PWM 주파수 기준으로 바뀜
    if new >= 0x010a and old <= 0x0109 and "servo.max_power_W" in v:
        old_p = v["servo.max_power_W"]
        if old_p.lower() != "nan":
            pwm = _f(v.get("servo.pwm_rate_hz", "40000"))
            v["servo.max_power_W"] = _num(_f(old_p) * pwm / 40000)
            notes.append(f"servo.max_power_W {old_p} → {v['servo.max_power_W']} (0x010a, PWM {pwm:g}Hz 기준)")

    # 0x010b: derate 온도 → margin
    if new >= 0x010b and old <= 0x010a:
        if "servo.derate_temperature" in v:
            fault = _f(v.get("servo.fault_temperature", "75"))
            margin = _num(fault - _f(v["servo.derate_temperature"]))
            notes.append(f"servo.derate_temperature {v['servo.derate_temperature']} → servo.temperature_margin {margin}")
            rename("servo.derate_temperature", "servo.temperature_margin", margin)
        if "servo.motor_derate_temperature" in v:
            d = v["servo.motor_derate_temperature"]
            fault = v.get("servo.motor_fault_temperature")
            if fault is not None and d.lower() != "nan" and fault.lower() != "nan":
                margin = _num(_f(fault) - _f(d))
                notes.append(f"servo.motor_derate_temperature {d} → servo.motor_temperature_margin {margin}")
                rename("servo.motor_derate_temperature", "servo.motor_temperature_margin", margin)
            else:
                del v["servo.motor_derate_temperature"]
                notes.append("servo.motor_derate_temperature 삭제 (fault 온도 없음)")

    # 0x010c: pll_filter_hz 정의가 바뀜 (같은 동작 = ×2.48)
    if new >= 0x010c and old <= 0x010b:
        for k in list(v):
            if re.fullmatch(r"motor_position\.sources\.\d+\.pll_filter_hz", k):
                nv = _num(_f(v[k]) * 2.48)
                notes.append(f"{k} {v[k]} → {nv} (0x010c, ×2.48)")
                v[k] = nv

    # 0x010e: pid_dq → pid_dq_hz / max_current_desired_rate
    if new >= 0x010e and old <= 0x010d:
        if "servo.pid_dq.max_desired_rate" in v:
            rename("servo.pid_dq.max_desired_rate", "servo.max_current_desired_rate",
                   v["servo.pid_dq.max_desired_rate"])
            notes.append("servo.pid_dq.max_desired_rate → servo.max_current_desired_rate")
        for k in ("servo.pid_dq.kp", "servo.pid_dq.ki"):
            if k in v:
                del v[k]
                notes.append(f"{k} 삭제 (0x010e 부터 캘리브레이션이 servo.pid_dq_hz 로 계산)")
    return v, notes
