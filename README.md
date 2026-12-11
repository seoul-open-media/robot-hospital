# 🏥 로봇 병원 2.0 (robot-hospital)

seoul-open-media 스튜디오의 moteus 액추에이터를 **한 줄 명령으로 세팅하고, 설정이 제대로 들어갔는지 확인하고, 기기마다 이력을 남기는** 도구입니다.

Slack `#moteus-hospital`, `#project-gf3`, 미디어시티 채널 등에 흩어져 있던 절차와 세팅값을 한곳에 모았습니다.

## 왜 만들었나

| 반복되던 문제 | 이 도구에서는 |
|---|---|
| 세팅 절차가 스레드마다 조금씩 다름 (flash → conf → calibrate → conf.sh → tview…) | `hospital setup` 하나로 같은 순서를 매번 똑같이 실행 |
| "백업한 세팅값이 업데이트 전 값이었다" (2025-06) | 세팅 전후로 자동 백업. 저장 후 **값을 하나씩 되읽어 비교** |
| `moteus_tool --write-config`는 거부된 줄이 있어도 성공으로 끝남 (268 업그레이드 때 `servo.i_gain` 등) | 거부된 키가 하나라도 있으면 **저장하지 않고 멈춤** |
| `conf write`를 잊어서 재부팅하면 값이 사라짐 | 도구가 직접 저장하고 검증 |
| 어느 모터가 어느 로봇에 들어갔는지, 펌웨어가 몇인지 아무도 모름 | 명찰(ACT-0001…) 대장 + 이벤트 이력 |
| 현장에서 폴트 번호를 보고 슬랙을 검색함 | `hospital diag`가 폴트 원인을 한국어로 설명 |
| 퇴사·인수인계 때마다 매뉴얼을 새로 씀 | 이 저장소 자체가 매뉴얼 |

## 설치 (작업실 노트북, Ubuntu)

```bash
source ~/myenv/bin/activate          # 기존 moteus 가상환경
cd ~/Documents/GitHub/robot-hospital
pip install -e .
hospital --help
```

하드웨어 없이 연습할 때는 모든 명령 앞에 `--sim`을 붙이세요.

```bash
hospital --sim setup --id 1 --profile middle_2026 --layer diff_left -y
```

## 🆕 펌웨어 원칙: 항상 최신

모든 프로파일의 기본값은 `firmware: latest`입니다. `hospital setup`을 실행하면 다음 순서로 진행됩니다.

1. GitHub `mjbots/moteus` 릴리스 가운데 **펌웨어 릴리스만** 골라 가장 최신 `.elf`를 받습니다. 같은 저장소에 `python/v1.1.3`, `rust/v0.5.5`, `cpp/v1.0.0` 태그가 섞여 있어서, 일반 "latest"를 그대로 쓰면 펌웨어가 아닌 릴리스를 집습니다. 펌웨어 태그는 두 형식이 쓰였습니다.
   - 예전: `0.1-20250920` — 스튜디오가 쓰던 263·268 시절
   - 현재: `firmware/v1.2.1` — v1.0.0부터
   `-rc.1` 같은 시험판은 제외합니다.
2. 기기 펌웨어가 그보다 오래됐으면 업데이트할지 묻고, 업로드한 뒤 버전이 맞는지 확인합니다.
3. 이미 최신이면 그대로 넘어갑니다.

```bash
hospital firmware update          # 인터넷 될 때 미리 받아두기 (~/.cache/robot-hospital/firmware)
hospital firmware list            # 받아 둔 파일과 버전
hospital setup ... --offline      # 현장에 인터넷이 없으면 캐시나 ~/Downloads의 가장 새 .elf 사용
hospital setup ... --keep-firmware   # 원칙 예외: 지금 버전 유지 (이력에 남음)
hospital setup ... --flash latest    # 버전과 상관없이 최신 펌웨어 다시 올리기
```

`diag`는 마지막으로 확인한 최신 버전보다 오래된 모터를 ⚠️로 표시합니다. 버전은 스튜디오에서 부르는 십진수와 함께 보여줍니다 (예: `0x010c (268)`, 최신은 `0x010200 (v1.2.0)` 꼴).

```bash
hospital firmware releases        # 릴리스별 첨부파일 이름 확인 (보드별 .elf 가 있는지 볼 때)
```

보드별 `.elf`가 따로 올라온 릴리스에서는 `profiles.yaml`의 `board:`(r4 / c1) 값으로 고릅니다. **맞는 보드 파일도 공용 파일도 없으면 아무거나 집지 않고 멈춥니다** — 다른 보드 펌웨어를 올리면 안 되기 때문입니다. 그때는 첨부파일 이름을 보고 `board:`를 고치거나 `--flash <파일>`로 직접 지정하세요.

릴리스에는 펌웨어와 **부트로더**가 같이 들어 있습니다. mjbots 디스코드에서 확인한 실제 이름은 이렇습니다.

```
20260121-moteus-c37aeed0e617c2bbb261b592f16ef0d44f491e14.elf      ← 펌웨어
20260121-bootloader-c37aeed0e617c2bbb261b592f16ef0d44f491e14.elf  ← 부트로더
```

부트로더를 펌웨어로 올리면 안 되므로, 이름에 `-moteus-`가 들어간 파일만 고르고 `bootloader`가 들어간 파일은 제외합니다.

> **아직 확인하지 못한 것:** `firmware/v1.2.x` 새 태그 체계의 첨부파일 이름은 직접 보지 못했습니다(이 작업 환경에서 GitHub API가 막혀 있고, 디스코드에도 아직 올라온 적이 없습니다). 위 이름은 예전 `0.1-YYYYMMDD` 릴리스 기준입니다. 작업실 노트북에서 `hospital firmware releases`를 한 번 실행해 확인해 주세요.

### 펌웨어가 바뀌어도 설정이 그대로 들어가도록: 자동 변환

스튜디오 cfg는 대부분 263~268 시절에 쓰였습니다. 최신 펌웨어에서는 키 이름이나 단위가 일부 바뀌었는데, `moteus_tool --write-config`는 **없는 키를 조용히 건너뜁니다**. 그래서 이 도구는 기기의 펌웨어 버전을 읽어서 mjbots 공식 업그레이드 규칙과 같은 공식으로 값을 옮겨 씁니다.

| 펌웨어 | 바뀐 점 | 변환 |
|---|---|---|
| 0x010a~ | `servo.max_power_W`가 PWM 기준으로 바뀜 | × PWM/40kHz (60kHz면 ×1.5) |
| 0x010b~ | `servo.derate_temperature`, `motor_derate_temperature` 없어짐 | `temperature_margin`, `motor_temperature_margin` = 폴트 − derate |
| 0x010c~ (268) | `pll_filter_hz` 정의 변경 | × 2.48 |
| 0x010e~ | `servo.pid_dq.*` → `pid_dq_hz`, `max_current_desired_rate` | 이름 변경, kp·ki는 캘리브레이션에 맡김 |

- 변환 결과 확인: `hospital show-profile middle_2026 --firmware 268`
- 새 펌웨어에서 직접 튜닝한 값이라 변환하면 안 되는 cfg는 첫 줄에 `# conf-version: 0x010c`처럼 적으세요.

## 🆕 GF3 모터 번호별 설정 (`profiles/robots.yaml`)

sign·감속비·PID가 모터 번호마다 다르기 때문에, 번호만 주면 알맞은 프로파일과 레이어를 자동으로 고릅니다.

```bash
hospital map gf3                         # 14개 모터 표
hospital setup --robot gf3 --motor 4     # CAN id 4, small_c1_4108_24v + sign_neg + ratio_direct
hospital diag --robot gf3                # 14개 전체를 지도와 비교
```

기준은 구글 시트 "GF3 motor sign and output ratio"(2026-07-11)입니다. 기록이 서로 엇갈리는 부분은 공유 시트 「모터 설정 파라미터 정리」의 "확인 필요" 탭에 모아 두었습니다.

## 자주 쓰는 명령

### 1. 새 모터 세팅 (원클릭)

```bash
# GF3 왼쪽 디퍼렌셜 중형, 진동 저감 PID
hospital --fdcanusb /dev/ttyACM0 setup --id 4 --profile middle_2026 \
    --layer diff_left --layer lownoise \
    --robot "GF3 왼어깨" --project 2027-홍콩

# 펌웨어부터 새로
hospital setup --id 1 --profile small_2023 --flash ~/Downloads/20250920-moteus-....elf
```

진행 순서는 다음과 같습니다. 단계마다 ✅ / ⚠️ / ❌ 로 결과가 표시됩니다.

1. 사전 점검: 전압, 폴트, 온도센서, 펌웨어
2. **변경 전 백업**: `registry/backups/<명찰>/..._before.cfg`
3. 펌웨어 업로드 (`--flash`가 있을 때만)
4. 초기화 (`--factory-reset`이 있을 때만. `conf default` 후 CAN id를 다시 넣음)
5. 공통 설정 쓰기 → 저장
6. **캘리브레이션**: 먼저 "몸체에서 분리했나요?" 하고 물어봄
7. 개별 설정(PID·방향·감속비) 쓰기 → 저장
8. 외부 엔코더 영점 (`--zero`가 있을 때만. 기존 `zero.sh`와 같은 동작)
9. **되읽기 검증**: 설정한 값을 전부 기기에서 다시 읽어 비교
10. 구동 테스트: tview의 `d pos nan 0.1 5`와 같은 동작. 이동량과 폴트 확인
11. 변경 후 백업, 대장 갱신, 이력 기록

질문 없이 진행하려면 `-y`를 붙이세요. 캘리브레이션이나 구동을 건너뛰려면 `--no-calibrate`, `--no-move`를 씁니다.

### 2. 현장 진단 (읽기만 함, 설정 안 바꿈)

```bash
hospital diag --ids 1-6                          # 전압·폴트·온도·펌웨어
hospital diag --ids 1-6 --project 2027-홍콩       # + 대장에 적힌 설정과 다른 값 찾기
```

예시 출력:
```
── id 1 (ACT-0001)
   ℹ️  모드: 폴트
   ❌ 폴트 33 모터 드라이버 폴트 — 대부분 전압 강하 … 배터리 잔량·전원 케이블·DC-DC 확인
   ⚠️  전압 11.8V < 기준 22.0V
   ⚠️  설정이 대장과 다름 1개: servo.pid_position.kp=20(기대 10)
```

### 3. 검증 · 백업 · 복원

```bash
hospital verify --tag ACT-0001                   # 대장 기준으로 비교
hospital verify --id 3 --profile small_2023 --layer diff_right
hospital backup --id 3 --tag ACT-0003
hospital restore --id 3 --tag ACT-0003 --file registry/backups/ACT-0003/..._before.cfg
```

> 백업 덤프에는 CAN id와 캘리브레이션 값이 들어 있습니다. **같은 모터에만** 되돌리세요. 다른 모터를 세팅할 때는 `setup`을 쓰세요.

### 4. 기기 대장

```bash
hospital devices list --project 2027-홍콩
hospital devices show ACT-0001                   # 정보 + 최근 이력
hospital devices set ACT-0001 status=repair notes="자석 고정 파츠 들뜸"
```

`status`: `active`(사용 중) · `spare`(여분) · `repair`(수리 중) · `retired`(폐기)

### 5. XBee 점검

```bash
hospital xbee --port /dev/ttyUSB0 --expect BD=7 DH=0 DL=0
```

9600 / 115200 등 보드레이트를 차례로 바꿔 가며 접속을 시도합니다. 펌웨어, PAN ID, 역할, 보드레이트, 목적지 주소를 읽어서 기대값과 비교합니다. 값을 바꾸지는 않습니다.

## 프로파일 (`profiles/`)

| 프로파일 | 대상 | 선택 레이어 |
|---|---|---|
| `small_2023` | 소형 기어드 (감속비 0.018307) | `sign_neg` `sign_pos` `ratio_direct` `pid_direct` |
| `middle_2026` | 중형 MJ5208 (conf_middle) | `sign_neg` `sign_pos` `lownoise` `v12` |
| `small_c1_4108_24v` | GF3 팔꿈치·손목 4008/4108 + C1 | ⚠️ **값 채워야 함** |
| `gf3_neck_2025` | GF3 목 13·14번 | `sign_neg` `sign_pos` |
| `gf3_arm_2024` | (보관) GF3 2024 설정 | `sgn_*` `shoulder_z` … |
| `c1_5008_24v` | 아해 5008 + C1 | ⚠️ **값 채워야 함** (아래 참고) |

- 레이어는 위에서 아래로 덮어씁니다 (나중 값이 이김). 각 cfg 파일 머리에 **출처 Slack 채널과 날짜**를 적어 두었습니다.
- 합쳐진 최종값 보기: `hospital show-profile small_2023 --layer ratio_direct --layer pid_direct`
- PID를 새로 튜닝했다면 tview에서 바꾸고 끝내지 마세요. **새 레이어 파일을 만들고 `profiles.yaml`의 `options`에 추가**한 다음 커밋해야 다음 사람도 같은 값을 씁니다.

## 처음 쓰기 전에 팀이 정할 것

1. **C1 값 옮기기.** 비공개 저장소 `2026_Moteus/Moteus2026/conf/`의 `4108_C1_24V`, `5008_C1_24V` 안에 있는 `conf set` 줄을 각각 `profiles/layers/small_c1_4108_24v.cfg`, `c1_5008_24v.cfg`로 복사하세요. 그래야 GF3 4~6·10~12번과 아해 C1을 세팅할 수 있습니다.
2. **아해 T4_CanFd 호환 확인.** 2024년에 T4_CanFd 제어 때문에 263으로 내린 기록이 있습니다. 최신 펌웨어 원칙을 적용하기 전에 아해 1대로 먼저 구동을 확인하세요.
3. **명찰 붙이기.** 지금 쓰는 모터부터 `ACT-0001`처럼 번호 스티커를 붙이고, `hospital setup`이나 `devices set`으로 대장에 올립니다.
4. 이 폴더를 팀 GitHub 저장소로 올리고, `registry/`도 **함께 커밋**합니다. 대장과 이력이 곧 기록입니다.

## 폴트(에러) 코드

`hospital diag`가 폴트 번호와 함께 아래 설명을 한국어로 보여줍니다. 노트북 없이 현장에서 볼 수 있게 표로도 정리했습니다. tview의 `fault` 값(레지스터 `0x00f`)입니다.

| 코드 | 이름 | 뜻 | 현장에서 확인할 것 | 펌웨어 비고 |
|---:|---|---|---|---|
| 32 | 캘리브레이션 실패 | 캘리브 중 자석을 못 읽음 | 자석 고정 들뜸, 간격, 무부하 여부 | |
| 33 | 모터 드라이버 폴트 | 대부분 전압 강하 | 배터리 잔량, 전원 케이블, DC-DC 용량 | 슬랙 메모의 "슬립 초과"는 오기 |
| 34 | 과전압 | 버스 전압 > `max_voltage` | 급감속 회생 전압, `max_voltage` 값 | |
| 35 | 엔코더 폴트 | 엔코더 값이 자석과 안 맞음 | 엔코더 배선, 자석 위치 | |
| 36 | 모터 미설정 | 캘리브레이션을 안 한 모터 | `hospital setup`으로 캘리브레이션 | |
| 37 | PWM 주기 초과 | 펌웨어 내부 오류 | 펌웨어 버전 | |
| 38 | 과열 | 드라이버(FET) 온도 초과 | 부하, PID 게인, 환기 | v1.2.0 이전엔 모터 과열도 38 |
| 39 | 한계 밖에서 시작 | 위치 한계 밖에서 제어 시작 | 영점 오프셋, `min`/`max` (보통 nan) | |
| 40 | 저전압 | 전압이 너무 낮음 | 배터리 충전, 전원 공급 | |
| 41 | 동작 중 설정 변경 | 구동 중 설정이 바뀜 | 정지 후 다시 명령 | |
| 42 | 세타 무효 | 정류용 엔코더가 무효 | 내부 엔코더, 캘리브 상태 | |
| 43 | 위치 무효 | 출력 엔코더가 무효 | 외부 엔코더(aux2), I2C 배선 | |
| 44 | 드라이버 활성화 실패 | 게이트 드라이버를 못 켬 | 하드웨어 점검, 보드 교체 | |
| 45 | stop position 중지됨 | 구식 stop position 사용 | 명령 방식 변경 | |
| 46 | 타이밍 위반 | 내부 타이밍 제약 위반 | 펌웨어 버전 | |
| 47 | BEMF + 가속제한 없음 | 가속 제한 없이 BEMF 사용 | `servo.bemf_feedforward_override` | |
| 48 | 한계값 오류 | `min`/`max`가 범위 밖 | `min`/`max` 값과 감속비 | |
| 49 | 위치 오차 초과 | 위치 오차가 한계 초과 | 기구 걸림, PID, 부하 | |
| 50 | 속도 오차 초과 | 속도 오차가 한계 초과 | 기구 걸림, 과한 속도 명령 | |
| 51 | FET 접합부 과열 | 추정 접합부 온도 초과 | 전원 투입 1분 경과 여부, 부하 | v1.2.0 신설, 제한 중 limit 106 |
| 52 | 모터 과열 | 모터 온도 초과 | `thermistor_ohm` 47000, 서미스터 배선 | v1.2.0부터 (이전 38) |

현장에서 특히 자주 보게 되는 것은 **33**과 **38 / 52**입니다.

- **33**은 이름이 "드라이버 폴트"라 보드 고장처럼 보이지만 대부분 **전원 쪽** 문제입니다. 배터리와 케이블부터 봅니다.
- **38과 52**는 펌웨어 버전에 따라 뜻이 갈립니다. v1.2.0부터 모터 과열이 52로 분리됐고, 그 이전에는 둘 다 38이었습니다.

### 동작 모드 (레지스터 `0x000`)

`hospital diag`가 "모드: 폴트"처럼 알려주는 값이고, tview에도 같은 숫자가 보입니다.

| 값 | 뜻 | 값 | 뜻 |
|---:|---|---:|---|
| 0 | 정지 (쓰면 폴트 해제) | 10 | 위치 |
| 1 | 폴트 | 11 | 타임아웃 |
| 2~4 | 준비중 | 12 | 제로 속도 |
| 5 | PWM | 13 | Stay within |
| 6~8 | 전압 / FOC / DQ | 14 | 인덕턴스 측정 |
| 9 | 전류 | 15 | 브레이크 |

## 알아 두면 좋은 것

- Slack 2026-01 메모에 "Fault 33 = 슬립 허용치 초과"라고 적혀 있지만, 공식 문서에서 33은 **모터 드라이버 폴트(대부분 전압 강하)**입니다. 12V로 운용했던 미디어시티 아해에서 33이 났던 것도 전원 쪽이 원인이었을 가능성이 큽니다.
- 캘리브레이션은 무부하 상태에서, 외부 엔코더를 출력 소스로 쓰는 설정이면 엔코더를 단 상태에서 해야 합니다 (#project-gf3 2026-01-21, #moteus-hospital 2024-07-04).
- `servo.motor_thermistor_ohm 47000`이 빠지면 모터 온도값이 이상하게 나옵니다. diag가 이 경우 경고를 띄웁니다.

### 최신 펌웨어(v1.2.x)에서 달라진 것 — 공식 릴리스 노트 기준

- **모터 과열 폴트 코드가 38 → 52로 바뀌었습니다.** 38을 모터 과열로 알고 있던 메모나 코드는 고쳐야 합니다. 이 도구의 폴트 표는 두 경우를 모두 설명합니다.
- **FET 접합부 온도 추정기가 추가되었습니다** (폴트 51, limit code 106, 설정 `servo.fet_junction_*`). 전원을 넣은 뒤 **약 1분 동안은 추정치가 안정되지 않아 순간 전류가 제한**됩니다. 전원 투입 직후 바로 움직여야 하는 공연·전시에서는 초반 토크가 약하게 느껴질 수 있습니다. `servo.fet_junction_hot_start`를 false로 두면 보드 온도센서 기준으로 시작하지만, 보호 기능을 약하게 만드는 선택이므로 팀이 정해야 합니다.
- **v1.2.1은 CAN-FD 응답이 유실·절단되던 버그를 고쳤습니다.** 64바이트 프레임의 마지막 22바이트에서 응답이 시작될 때 생기던 문제입니다. GF3에서 겪은 CAN 통신 에러와 관련이 있을 수 있어, 최신으로 올릴 이유가 하나 더 생겼습니다.
- moteus-c1 aux1 핀에 풀업 모드가 추가되었습니다. 스튜디오는 외부 엔코더를 aux2에 쓰고 있어 당장 영향은 없습니다.

## 구조

```
hospital/        도구 코드 (cli, ops=절차, link=모터 통신·가상모터, firmware=최신 펌웨어, compat=버전별 키 변환, cfg, registry, faults, xbee)
profiles/robots.yaml  로봇별 모터 번호 지도 (GF3)
profiles/        profiles.yaml + layers/*.cfg
registry/        devices.yaml(대장), history/*.jsonl(이력), backups/(설정 덤프)
tests/           pytest — 하드웨어 없이 가상 모터로 40개 시나리오 검증
```

```bash
pip install pytest && pytest -q
```

## 다음 단계 아이디어

- 명찰 QR 라벨 출력 (`devices label ACT-0001`)
- T4 CanFD · SMA controller 같은 보드도 대장에 넣기 (`--tag-prefix BRD`)
- 프로젝트별 패킹 리스트 자동 생성: 대장의 `project` + 여분 수량
