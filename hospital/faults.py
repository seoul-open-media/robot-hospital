"""moteus 폴트 코드 (레지스터 0x00f) 한국어 설명 + 스튜디오 메모.

출처: https://mjbots.github.io/moteus/protocol/registers/#0x00f-fault-code
"""

FAULTS = {
    32: ("캘리브레이션 실패", "캘리브레이션 중 엔코더가 자석을 못 읽음. 자석 고정 파츠 들뜸 확인 (2025-10 미디어시티 아해 id2 사례)."),
    33: ("모터 드라이버 폴트", "대부분 전압 강하 — 전원이 전류 요구를 못 따라감. 배터리 잔량·전원 케이블·DC-DC 확인. "
         "※ 2026-01 슬랙 메모의 '33 = 슬립 초과'는 공식 문서와 다름."),
    34: ("과전압", "버스 전압이 servo.max_voltage 초과. 급감속 시 회생전압일 수 있음."),
    35: ("엔코더 폴트", "엔코더 값이 자석이 있는 상태와 맞지 않음. 엔코더 배선·자석 확인."),
    36: ("모터 미설정", "캘리브레이션을 안 한 모터. hospital setup 으로 캘리브레이션."),
    37: ("PWM 주기 초과", "펌웨어 내부 오류. 펌웨어 버전 확인."),
    38: ("FET 과열", "드라이버 온도가 servo.fault_temperature 초과. 부하·PID·환기 확인."),
    39: ("위치 한계 밖에서 시작", "servopos.position_min/max 범위 밖에서 위치제어 시작."),
    40: ("저전압", "전압이 너무 낮음. 배터리 충전 상태 확인."),
    41: ("동작 중 설정 변경", "구동 중에 정지가 필요한 설정이 바뀜. 정지 후 다시 명령."),
    42: ("세타 무효", "정류(commutation)용 엔코더가 유효하지 않음."),
    43: ("위치 무효", "출력 엔코더가 유효하지 않음. 외부 엔코더(aux2) 연결 확인."),
    44: ("드라이버 활성화 실패", "MOSFET 게이트 드라이버를 켤 수 없음. 하드웨어 점검."),
    45: ("stop position 사용 중지됨", "구식 stop position 을 속도/가속 제한과 같이 사용."),
    46: ("타이밍 위반", "내부 타이밍 제약 위반."),
    47: ("BEMF 피드포워드 + 가속 제한 없음", "servo.bemf_feedforward_override 확인."),
    48: ("한계값 오류", "position_min/max 가 유효 범위 밖."),
    49: ("위치 오차 초과", "servo.fault_position_error 초과. 기구 걸림 또는 PID 확인."),
    50: ("속도 오차 초과", "servo.fault_velocity_error 초과."),
    51: ("FET 접합부 과열", "추정 접합부 온도 초과."),
    52: ("모터 과열", "servo.motor_fault_temperature 초과. 온도센서 값이 이상하면 servo.motor_thermistor_ohm=47000 확인."),
}

MODES = {
    0: "정지", 1: "폴트", 2: "준비중", 3: "준비중", 4: "준비중", 5: "PWM", 6: "전압", 7: "전압 FOC",
    8: "전압 DQ", 9: "전류", 10: "위치", 11: "타임아웃", 12: "제로 속도", 13: "Stay within",
    14: "인덕턴스 측정", 15: "브레이크",
}


def describe(code: int) -> str:
    if not code:
        return "없음"
    name, hint = FAULTS.get(code, ("알 수 없는 폴트", "펌웨어 버전별 문서 확인"))
    return f"{code} {name} — {hint}"
