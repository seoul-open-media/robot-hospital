"""세팅·검증·진단 절차. CLI 와 테스트가 같이 쓴다."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import cfg, faults, firmware as fwmod
from .link import BaseLink, LinkError
from .profiles import Profile
from .registry import Registry


class Abort(RuntimeError):
    pass


@dataclass
class Report:
    steps: list[tuple[str, str, str]] = field(default_factory=list)  # (단계, 결과, 메모)
    ok: bool = True

    def add(self, step: str, result: str, note: str = "") -> None:
        icon = {"ok": "✅", "skip": "⏭️ ", "warn": "⚠️ ", "fail": "❌"}[result]
        print(f"{icon} {step}" + (f" — {note}" if note else ""))
        self.steps.append((step, result, note))
        if result == "fail":
            self.ok = False

    def summary(self) -> dict:
        return {"ok": self.ok, "steps": [{"step": s, "result": r, "note": n} for s, r, n in self.steps]}


def ask(msg: str, yes: bool) -> bool:
    if yes:
        print(f"   {msg} → 자동 승인(--yes)")
        return True
    try:
        return input(f"   {msg} [y/N] ").strip().lower() in ("y", "yes", "ㅇ")
    except EOFError:
        return False


# ---------------------------------------------------------------------------
def check_status(st: dict, min_voltage: float = 0.0) -> list[tuple[str, str]]:
    """상태값을 보고 (결과, 메모) 목록을 돌려준다."""
    out = []
    if st.get("fault"):
        out.append(("fail", "폴트 " + faults.describe(st["fault"])))
    v = st.get("voltage", math.nan)
    if math.isnan(v):
        out.append(("warn", "전압을 읽지 못함"))
    elif min_voltage and v < min_voltage:
        out.append(("warn", f"전압 {v:.1f}V < 기준 {min_voltage:.1f}V — 배터리/전원 확인 (Fault 33·40 원인)"))
    t = st.get("temperature", math.nan)
    if not math.isnan(t) and t > 60:
        out.append(("warn", f"드라이버 온도 {t:.0f}°C"))
    mt = st.get("motor_temperature", math.nan)
    if math.isnan(mt) or mt < -20 or mt > 120:
        out.append(("warn", f"모터 온도센서 값 이상({mt}) — 서미스터 배선, servo.motor_thermistor_ohm=47000 확인"))
    elif mt > 50:
        out.append(("warn", f"모터 온도 {mt:.0f}°C — 과열 주의"))
    if not out:
        out.append(("ok", f"{v:.1f}V, 드라이버 {t:.0f}°C, 모터 {mt:.0f}°C, 펌웨어 {st.get('firmware')}"))
    return out


async def backup(link: BaseLink, reg: Registry, tag: str, label: str) -> str:
    values = await link.conf_enumerate()
    path = reg.backup_path(tag, label)
    # moteus_tool --restore-config 로 바로 되돌릴 수 있는 덤프 형식
    path.write_text("".join(f"{k} {v}\n" for k, v in values.items()), encoding="utf-8")
    return str(path)


async def _firmware_step(link, rep, prof, st, flash, keep_firmware, online, yes, resolver):
    want = flash or (None if keep_firmware else prof.firmware)
    if not want:
        rep.add("펌웨어", "skip", "--keep-firmware" if keep_firmware else "프로파일에 펌웨어 지정 없음")
        return
    resolver = resolver or (lambda spec: fwmod.resolve(spec, board=prof.board, online=online))
    try:
        fw = resolver(want)
    except Exception as e:
        if flash:
            raise Abort(f"펌웨어 준비 실패: {e}")
        rep.add("펌웨어", "warn", f"최신 펌웨어를 확인하지 못해 현재 버전 유지 ({e})")
        return
    cur = fwmod.parse_version(st.get("firmware"))
    label = f"{fw.name}" + (f" [{fw.tag}]" if fw.tag else "") + f" = {fw.version_hex}"
    if not flash and cur is not None and fw.version is not None and cur >= fw.version:
        rep.add("펌웨어", "ok", f"이미 최신 {fwmod.fmt(cur)} ({label})")
        return
    if not flash and not ask(f"펌웨어 {fwmod.fmt(cur)} → {label} 로 업데이트합니다. 계속?", yes):
        rep.add("펌웨어", "warn", f"사용자가 업데이트 건너뜀 — 현재 {fwmod.fmt(cur)}, 최신 {fw.version_hex}")
        return
    if link.tool("--flash", str(fw.path)) != 0:
        raise Abort("펌웨어 업로드 실패")
    st2 = await link.status()
    new = fwmod.parse_version(st2.get("firmware"))
    if fw.version is not None and new != fw.version:
        raise Abort(f"업로드 후 버전이 {fwmod.fmt(new)} — 기대 {fw.version_hex}")
    rep.add("펌웨어", "ok", f"{fwmod.fmt(cur)} → {fwmod.fmt(new)} ({fw.name})")


async def apply_and_write(link: BaseLink, values: dict, force: bool) -> list[str]:
    rejected = await link.apply(values)
    if rejected and not force:
        raise Abort("기기가 거부한 설정이 있어 저장하지 않고 멈춤 (펌웨어 버전과 맞지 않는 키일 가능성):\n  "
                    + "\n  ".join(rejected) + "\n  --force 로 무시하고 진행 가능")
    await link.conf_write()
    return rejected


async def verify(link: BaseLink, expected: dict) -> list[tuple[str, str, str | None]]:
    actual = {}
    for k in expected:
        actual[k] = await link.conf_get(k)
    return cfg.diff(expected, {k: v for k, v in actual.items() if v is not None})


async def zero_external(link: BaseLink) -> int:
    raw = await link.read_external_raw()
    await link.command(f"conf set motor_position.sources.1.offset {-raw}")
    await link.conf_write()
    return -raw


# ---------------------------------------------------------------------------
async def setup(link: BaseLink, reg: Registry, prof: Profile, layers: list[str], tag: str, *,
                flash: str | None = None, keep_firmware: bool = False, online: bool = True,
                factory_reset: bool = False, calibrate: bool = True,
                zero: bool = False, move: bool = True, yes: bool = False, force: bool = False,
                device_fields: dict | None = None, fw_resolver=None) -> Report:
    rep = Report()
    print(f"\n🏥 로봇 병원 — {tag} (CAN id {link.can_id}) / 프로파일 {prof.name} + {layers or '레이어 없음'}\n")

    try:
        # 0. 준비
        missing = prof.missing_files(layers)
        if missing:
            raise Abort("프로파일 레이어 파일이 없음: " + ", ".join(str(m) for m in missing))
        try:
            st = await link.status()
        except LinkError as e:
            raise Abort(str(e))
        for result, note in check_status(st, prof.min_voltage):
            # 세팅 전 폴트는 흔하다(36 미설정 등) → 경고로만
            rep.add("사전 점검", "warn" if result == "fail" else result, note)

        # 1. 백업
        rep.add("변경 전 백업", "ok", await backup(link, reg, tag, "before"))

        # 2. 펌웨어 — 원칙: 최신 펌웨어
        await _firmware_step(link, rep, prof, st, flash, keep_firmware, online, yes, fw_resolver)

        # 3. 초기화
        if factory_reset:
            if not ask("conf default 로 모든 설정을 지웁니다 (CAN id 는 다시 넣음). 계속?", yes):
                raise Abort("사용자가 취소")
            await link.command("conf default")
            await link.command(f"conf set id.id {link.can_id}")
            await link.conf_write()
            rep.add("설정 초기화", "ok", f"conf default, id.id={link.can_id}")

        # 4. 공통값 — 기기 펌웨어 버전에 맞게 키 변환
        target = fwmod.parse_version((await link.status()).get("firmware"))
        notes: list[str] = []
        expected = prof.full_values(layers, target, notes)
        if notes:
            rep.add("펌웨어 맞춤 변환", "ok", f"{fwmod.fmt(target)} 기준 {len(notes)}건\n      " + "\n      ".join(notes))
        common = prof.common_values(target)
        rej = await apply_and_write(link, common, force)
        rep.add("공통 설정 쓰기", "warn" if rej else "ok",
                f"{len(common)}개" + (f", 거부 {len(rej)}개 무시" if rej else ""))

        # 5. 캘리브레이션
        if calibrate:
            warn = prof.calibrate.get("warn", "")
            if not ask(f"캘리브레이션 — {warn}. 준비됐나요?", yes):
                raise Abort("사용자가 캘리브레이션 취소")
            if link.tool("--calibrate", "--cal-bw-hz", str(prof.calibrate.get("bw_hz", 1000))) != 0:
                raise Abort("캘리브레이션 실패 — Fault 32(자석/엔코더)·33(전원) 확인")
            rep.add("캘리브레이션", "ok", f"bw {prof.calibrate.get('bw_hz', 1000)} Hz")
        else:
            rep.add("캘리브레이션", "skip", "--no-calibrate")

        # 6. 개별값
        post = prof.post_values(layers, target)
        if post:
            rej = await apply_and_write(link, post, force)
            rep.add("개별 설정 쓰기", "warn" if rej else "ok", f"{len(post)}개 ({', '.join(layers) or '기본'})")
        else:
            rep.add("개별 설정 쓰기", "skip", "개별 레이어 없음")

        # 7. 외부 엔코더 영점
        if zero and prof.zero_external_encoder:
            if ask("관절을 영점 자세에 두었나요? 현재 위치를 외부 엔코더 0 으로 저장합니다.", yes):
                off = await zero_external(link)
                rep.add("외부 엔코더 영점", "ok", f"offset {off}")
            else:
                rep.add("외부 엔코더 영점", "skip", "사용자가 건너뜀")
        else:
            rep.add("외부 엔코더 영점", "skip", "--zero 없음" if prof.zero_external_encoder else "이 프로파일은 해당 없음")

        # 8. 되읽기 검증 — 이번 작업의 핵심
        d = await verify(link, expected)
        if d:
            lines = [f"{k}: 기대 {e} / 실제 {a}" for k, e, a in d]
            rep.add("설정 되읽기 검증", "fail", f"{len(d)}개 불일치\n      " + "\n      ".join(lines))
        else:
            rep.add("설정 되읽기 검증", "ok", f"{len(expected)}개 모두 일치")

        # 9. 상태
        st = await link.status()
        for result, note in check_status(st, prof.min_voltage):
            rep.add("세팅 후 상태", result, note)

        # 10. 구동 테스트
        if move and rep.ok:
            tm = prof.test_move
            if ask(f"구동 테스트: 속도 {tm['velocity']} rev/s, 최대토크 {tm['max_torque']}, {tm['seconds']}초. "
                   "모터 주변 비웠나요?", yes):
                samples = await link.move(tm["velocity"], tm["max_torque"], tm["seconds"])
                fault = next((s["fault"] for s in samples if s["fault"]), 0)
                travel = samples[-1]["position"] - samples[0]["position"] if samples else 0
                if fault:
                    rep.add("구동 테스트", "fail", faults.describe(fault))
                elif abs(travel) < abs(tm["velocity"]) * tm["seconds"] * 0.3:
                    rep.add("구동 테스트", "warn", f"이동량 {travel:+.3f} rev — 기대보다 작음 (걸림/토크 부족?)")
                else:
                    rep.add("구동 테스트", "ok", f"이동량 {travel:+.3f} rev")
            else:
                rep.add("구동 테스트", "skip", "사용자가 건너뜀")
        else:
            rep.add("구동 테스트", "skip", "--no-move" if not move else "앞 단계 실패")

    except Abort as e:
        rep.add("중단", "fail", str(e))

    # 11. 기록
    try:
        st = await link.status()
        fw = st.get("firmware")
    except LinkError:
        fw = None
    if rep.ok:
        try:
            rep.add("변경 후 백업", "ok", await backup(link, reg, tag, "after"))
        except LinkError as e:
            rep.add("변경 후 백업", "warn", str(e))
    fields = dict(device_fields or {})
    fields.update(can_id=link.can_id, profile=prof.name, layers=list(layers), firmware=fw)
    if rep.ok:
        fields.setdefault("status", "active")
    reg.upsert(tag, **fields)
    reg.log(tag, "setup", profile=prof.name, layers=list(layers), can_id=link.can_id, firmware=fw,
            **rep.summary())
    print(f"\n{'🎉 완료' if rep.ok else '🩺 문제 있음'} — 이력: registry/history/{tag}.jsonl\n")
    return rep


async def diag(link: BaseLink, min_voltage: float, reg: Registry | None = None,
               tag: str | None = None, profiles: dict | None = None,
               latest_fw: int | None = None) -> list[tuple[str, str]]:
    try:
        st = await link.status()
    except LinkError as e:
        return [("fail", str(e))]
    out = check_status(st, min_voltage)
    out.insert(0, ("info", f"모드: {faults.MODES.get(st['mode'], st['mode'])}"))
    latest = fwmod.known_latest_version() if latest_fw is None else latest_fw
    cur = fwmod.parse_version(st.get("firmware"))
    if latest is not None and cur is not None and cur < latest:
        out.append(("warn", f"펌웨어 {fwmod.fmt(cur)} < 최신 {fwmod.fmt(latest)} — hospital setup 또는 --flash latest"))
    if reg and tag and profiles:
        dev = reg.get(tag)
        if dev and dev.get("profile") in profiles:
            prof = profiles[dev["profile"]]
            if dev.get("firmware") and st.get("firmware") and dev["firmware"] != st["firmware"]:
                out.append(("warn", f"펌웨어가 대장 기록({dev['firmware']})과 다름: {st['firmware']}"))
            d = await verify(link, prof.full_values(dev.get("layers") or [], cur))
            if d:
                out.append(("warn", f"설정이 대장과 다름 {len(d)}개: " +
                            ", ".join(f"{k}={a}(기대 {e})" for k, e, a in d[:6]) + (" …" if len(d) > 6 else "")))
            else:
                out.append(("ok", f"설정이 대장({prof.name} {dev.get('layers') or ''})과 일치"))
    return out
