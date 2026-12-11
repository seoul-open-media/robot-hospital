"""moteus 설정 파일(cfg) 읽기·합치기·비교.

두 가지 형식을 모두 읽는다.
  - 쓰기 형식:  conf set servo.pid_position.kp 6
  - 덤프 형식:  servo.pid_position.kp 6        (moteus_tool --dump-config 출력)
'conf write' 줄과 주석(#)은 무시한다. 저장은 도구가 직접 한다.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from pathlib import Path

# 덤프에 들어 있지만 기기마다 달라서 다른 기기에 복사하면 안 되는 값
DEVICE_SPECIFIC_PREFIXES = (
    "id.",                      # CAN ID — 덤프를 다른 모터에 올리면 ID가 덮어써짐
    "motor.poles",              # 캘리브레이션 결과
    "motor.offset",
    "motor.resistance_ohm",
    "motor.v_per_hz",
    "motor.Kv",
    "motor.phase_invert",
    "motor.cogging",
    "motor_position.sources.0.offset",
    "motor_position.sources.1.offset",  # 외부 엔코더 영점
)


def parse_lines(text: str) -> "OrderedDict[str, str]":
    out: "OrderedDict[str, str]" = OrderedDict()
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line == "conf write" or line == "conf-write":
            continue
        parts = line.split()
        if parts[:2] == ["conf", "set"]:
            parts = parts[2:]
        if len(parts) < 2:
            raise ValueError(f"해석할 수 없는 줄: {raw!r}")
        key, value = parts[0], " ".join(parts[1:])
        out.pop(key, None)  # 순서도 나중 값 위치로
        out[key] = value
    return out


def load(path: Path) -> "OrderedDict[str, str]":
    return parse_lines(Path(path).read_text(encoding="utf-8"))


def merge(*layers: "OrderedDict[str, str]") -> "OrderedDict[str, str]":
    out: "OrderedDict[str, str]" = OrderedDict()
    for layer in layers:
        for k, v in layer.items():
            out.pop(k, None)
            out[k] = v
    return out


def render(values: "OrderedDict[str, str]", with_write: bool = True) -> str:
    lines = [f"conf set {k} {v}" for k, v in values.items()]
    if with_write:
        lines.append("conf write")
    return "\n".join(lines) + "\n"


def strip_device_specific(values: "OrderedDict[str, str]") -> "OrderedDict[str, str]":
    return OrderedDict(
        (k, v) for k, v in values.items()
        if not any(k == p or k.startswith(p) for p in DEVICE_SPECIFIC_PREFIXES)
    )


def same_value(expected: str, actual: str, rel_tol: float = 1e-4) -> bool:
    """'nan' == 'nan', '2' == '2.000000', 0.018307 ≈ 0.0183070004 처리."""
    e, a = expected.strip(), actual.strip()
    if e == a:
        return True
    try:
        fe, fa = float(e), float(a)
    except ValueError:
        return e.lower() == a.lower()
    if math.isnan(fe) and math.isnan(fa):
        return True
    return math.isclose(fe, fa, rel_tol=rel_tol, abs_tol=1e-9)


def diff(expected: "OrderedDict[str, str]", actual: dict) -> list[tuple[str, str, str | None]]:
    """(key, 기대값, 실제값) 목록. 실제값 None 은 기기에 해당 키가 없음."""
    out = []
    for k, v in expected.items():
        a = actual.get(k)
        if a is None or not same_value(v, a):
            out.append((k, v, a))
    return out
