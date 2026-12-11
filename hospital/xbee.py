"""XBee 설정 점검 (AT 명령 모드).

보드레이트가 9600 / 115200 으로 섞여 쓰인 기록이 있어서, 응답할 때까지 여러 속도를 차례로 시도한다.
읽기만 한다. 값을 바꾸지 않는다 (바꾸려면 XCTU 사용).
"""
from __future__ import annotations

import time

BAUD_INDEX = {"3": 9600, "4": 19200, "5": 38400, "6": 57600, "7": 115200}
QUERIES = ["VR", "HV", "ID", "CH", "CE", "AP", "BD", "SH", "SL", "DH", "DL", "NI"]
LABELS = {"VR": "펌웨어", "HV": "하드웨어", "ID": "PAN ID", "CH": "채널", "CE": "코디네이터/역할",
          "AP": "API 모드", "BD": "보드레이트", "SH": "주소 상위", "SL": "주소 하위",
          "DH": "목적지 상위", "DL": "목적지 하위", "NI": "이름"}


def _cmd(ser, text: str, wait: float = 0.3) -> str:
    ser.reset_input_buffer()
    ser.write(text.encode())
    time.sleep(wait)
    return ser.read(ser.in_waiting or 64).decode(errors="replace").strip()


def enter_command_mode(port: str, bauds: list[int]):
    import serial
    for baud in bauds:
        ser = serial.Serial(port, baud, timeout=0.5)
        time.sleep(1.1)                       # guard time
        ser.reset_input_buffer()
        ser.write(b"+++")
        time.sleep(1.2)
        resp = ser.read(ser.in_waiting or 3).decode(errors="replace")
        if "OK" in resp:
            return ser, baud
        ser.close()
    return None, None


def inspect(port: str, baud: int | None = None) -> tuple[int | None, dict]:
    bauds = [baud] if baud else [9600, 115200, 57600, 38400, 19200]
    ser, found = enter_command_mode(port, bauds)
    if ser is None:
        return None, {}
    values = {}
    try:
        for q in QUERIES:
            values[q] = _cmd(ser, f"AT{q}\r")
    finally:
        _cmd(ser, "ATCN\r")
        ser.close()
    return found, values


def check(values: dict, expect: dict) -> list[str]:
    problems = []
    for k, v in expect.items():
        got = values.get(k.upper())
        if got is None or got.upper().lstrip("0") != v.upper().lstrip("0"):
            problems.append(f"AT{k.upper()}: 기대 {v} / 실제 {got}")
    return problems
