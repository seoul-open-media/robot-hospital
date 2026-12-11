"""hospital — 로봇 병원 2.0 명령줄 도구."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.error
from pathlib import Path

from . import cfg, firmware as fwmod, ops, xbee
from .link import LinkError, RealLink, SimLink
from .profiles import load_all, load_robots, motor_plan
from .registry import Registry

HERE = Path(__file__).resolve().parent.parent


def parse_ids(text: str) -> list[int]:
    ids = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            ids.extend(range(int(a), int(b) + 1))
        elif part.strip():
            ids.append(int(part))
    return ids


def transport_argv(a) -> list[str]:
    argv = []
    for opt in ("fdcanusb", "can_chan", "can_iface", "force_transport"):
        v = getattr(a, opt, None)
        if v:
            argv += [f"--{opt.replace('_', '-')}", v]
    if getattr(a, "can_disable_brs", False):
        argv.append("--can-disable-brs")
    return argv


def make_link(a, can_id: int):
    if a.sim:
        return SimLink(can_id=can_id, voltage=a.sim_voltage, fault=a.sim_fault)
    return RealLink(can_id, transport_argv(a))


def sim_resolver():
    def resolve(spec):
        return fwmod.Firmware(path=Path("sim-latest.elf"), name="20261109-moteus-sim.elf",
                              tag="firmware v1.2.0 (sim)", version=SimLink.LATEST)
    return resolve


# ---------------------------------------------------------------------------
def cmd_profiles(a, profs, reg):
    for name, p in profs.items():
        miss = p.missing_files()
        print(f"■ {name}  {'(⚠️ 레이어 파일 없음: ' + ', '.join(m.name for m in miss) + ')' if miss else ''}")
        print(f"   {p.description} / {p.controller} / 펌웨어 {p.firmware or '미지정'}")
        print(f"   공통: {', '.join(p.common_layers)}   개별: {', '.join(p.layers) or '-'}")
        print(f"   --layer 선택: {', '.join(p.options) or '-'}\n")


def cmd_show(a, profs, reg):
    p = profs[a.profile]
    notes: list[str] = []
    values = p.full_values(a.layer, fwmod.parse_version(a.firmware), notes)
    for n in notes:
        sys.stdout.write(f"# 변환: {n}\n")
    sys.stdout.write(cfg.render(values))


async def cmd_setup(a, profs, reg):
    fields = {k: getattr(a, k) for k in ("kind", "controller", "project", "notes") if getattr(a, k, None)}
    if a.motor_model:
        fields["motor"] = a.motor_model
    if a.robot_map:
        if a.motor is None:
            print("❌ --robot 를 쓸 때는 --motor 번호가 필요합니다")
            return 2
        plan = motor_plan(load_robots(a.profiles), a.robot_map, a.motor)
        profile, layers, can_id = plan["profile"], plan["layers"] + a.layer, a.id or plan["can_id"]
        fields["robot"] = a.where or plan["robot_label"]
        print(f"🗺️  {plan['robot_label']} → id {can_id}, {profile} + {layers}")
        if plan.get("check"):
            print(f"   ⚠️  지도 메모: {plan['check']}")
    else:
        if a.id is None or not a.profile:
            print("❌ --robot/--motor 를 쓰거나, --id 와 --profile 을 함께 주세요")
            return 2
        profile, layers, can_id = a.profile, a.layer, a.id
        if a.where:
            fields["robot"] = a.where
    p = profs[profile]
    tag = a.tag if a.tag != "auto" else reg.next_tag(a.tag_prefix)
    link = make_link(a, can_id)
    rep = await ops.setup(link, reg, p, layers, tag, flash=a.flash, keep_firmware=a.keep_firmware,
                          online=not a.offline, fw_resolver=sim_resolver() if a.sim else None,
                          factory_reset=a.factory_reset,
                          calibrate=not a.no_calibrate, zero=a.zero, move=not a.no_move,
                          yes=a.yes, force=a.force, device_fields=fields)
    return 0 if rep.ok else 1


async def cmd_verify(a, profs, reg):
    if a.tag:
        dev = reg.get(a.tag)
        if not dev:
            print(f"대장에 없는 명찰: {a.tag}")
            return 2
        p, layers, can_id = profs[dev["profile"]], dev.get("layers") or [], a.id or dev.get("can_id")
    else:
        p, layers, can_id = profs[a.profile], a.layer, a.id
    link = make_link(a, can_id)
    cur = fwmod.parse_version((await link.status()).get("firmware"))
    d = await ops.verify(link, p.full_values(layers, cur))
    if d:
        print(f"❌ {len(d)}개 불일치 ({p.name} {layers})")
        for k, e, v in d:
            print(f"   {k}: 기대 {e} / 실제 {v}")
        return 1
    print(f"✅ {len(p.full_values(layers))}개 모두 일치 ({p.name} {layers})")
    return 0


async def cmd_diag(a, profs, reg):
    tags = {d.get("can_id"): d["tag"] for d in reg.all() if a.project and d.get("project") == a.project}
    robots = load_robots(a.profiles)
    if a.robot_map:
        ids = parse_ids(a.ids) if a.ids else sorted(robots[a.robot_map]["motors"])
    elif a.ids:
        ids = parse_ids(a.ids)
    else:
        print("❌ --ids 또는 --robot 이 필요합니다")
        return 2
    worst = 0
    for can_id in ids:
        link = make_link(a, can_id)
        tag = a.tag or tags.get(can_id)
        label = ""
        if a.robot_map:
            plan = motor_plan(robots, a.robot_map, can_id)
            label = f" {plan['robot_label']}"
        print(f"── id {can_id}{label}" + (f" ({tag})" if tag else ""))
        results = await ops.diag(link, a.min_voltage, reg, tag, profs)
        if a.robot_map and not tag:
            prof = profs[plan["profile"]]
            if not prof.missing_files(plan["layers"]):
                cur = fwmod.parse_version((await link.status()).get("firmware"))
                d = await ops.verify(link, prof.full_values(plan["layers"], cur))
                results.append(("warn", f"지도와 다른 설정 {len(d)}개: " + ", ".join(
                    f"{k}={v}(기대 {e})" for k, e, v in d[:5]) + (" …" if len(d) > 5 else ""))
                    if d else ("ok", f"지도({plan['profile']} {plan['layers']})와 일치"))
            else:
                results.append(("warn", f"{plan['profile']} 레이어 파일이 없어 설정 비교 생략"))
        for result, note in results:
            icon = {"info": "ℹ️ ", "ok": "✅", "warn": "⚠️ ", "fail": "❌"}[result]
            print(f"   {icon} {note}")
            worst = max(worst, {"info": 0, "ok": 0, "warn": 1, "fail": 2}[result])
        if tag:
            reg.log(tag, "diag", can_id=can_id)
    return worst


async def cmd_backup(a, profs, reg):
    link = make_link(a, a.id)
    path = await ops.backup(link, reg, a.tag, a.label)
    reg.log(a.tag, "backup", path=path, can_id=a.id)
    print(f"✅ 백업: {path}\n   되돌리기: hospital restore --id {a.id} --tag {a.tag} --file {path}")
    return 0


async def cmd_restore(a, profs, reg):
    link = make_link(a, a.id)
    if not ops.ask(f"{a.file} 를 id {a.id} 에 되돌립니다 (캘리브레이션 값 포함). 같은 모터의 백업이 맞나요?", a.yes):
        return 1
    await ops.backup(link, reg, a.tag, "before-restore")
    rc = link.tool("--restore-config", a.file)
    reg.log(a.tag, "restore", file=a.file, rc=rc)
    return rc


async def cmd_zero(a, profs, reg):
    link = make_link(a, a.id)
    if not ops.ask("관절을 영점 자세에 두었나요?", a.yes):
        return 1
    off = await ops.zero_external(link)
    reg.log(a.tag, "zero", offset=off, can_id=a.id)
    print(f"✅ motor_position.sources.1.offset = {off} 저장")
    return 0


def cmd_devices(a, profs, reg):
    if a.action == "list":
        rows = [d for d in reg.all()
                if (not a.project or d.get("project") == a.project)
                and (not a.status or d.get("status") == a.status)]
        print(f"{'명찰':<10}{'상태':<8}{'id':>4}  {'프로파일':<14}{'로봇/위치':<22}{'프로젝트':<18}펌웨어")
        for d in rows:
            print(f"{d['tag']:<10}{d.get('status',''):<8}{str(d.get('can_id','')):>4}  {d.get('profile',''):<14}"
                  f"{str(d.get('robot','')):<22}{str(d.get('project','')):<18}{d.get('firmware') or ''}")
        print(f"\n총 {len(rows)}대")
    elif a.action == "show":
        d = reg.get(a.tag)
        print(json.dumps(d, ensure_ascii=False, indent=2))
        for h in reg.history(a.tag)[-a.last:]:
            ok = h.get("ok")
            print(f"  {h['time']}  {h['event']:<8} {h.get('who','')}"
                  + ("" if ok is None else ("  ✅" if ok else "  ❌")))
    elif a.action == "set":
        fields = {}
        for kv in a.fields:
            k, v = kv.split("=", 1)
            fields[k] = int(v) if k == "can_id" else v
        d = reg.upsert(a.tag, **fields)
        reg.log(a.tag, "edit", **fields)
        print(json.dumps(d, ensure_ascii=False, indent=2))
    return 0


def cmd_map(a, profs, reg):
    robots = load_robots(a.profiles)
    r = robots[a.robot_name]
    print(f"{r.get('name', a.robot_name)} — 출처: {r.get('source', '')}\n")
    keys = ["motor_position.sources.1.sign", "motor_position.output.sign",
            "motor_position.rotor_to_output_ratio", "servo.pid_position.kp",
            "servo.pid_position.ki", "servo.pid_position.kd", "servo.max_position_slip"]
    short = ["src1.sign", "out.sign", "ratio", "kp", "ki", "kd", "slip"]
    print(f"{'#':>3} {'관절':<20}{'프로파일':<19}" + "".join(f"{h:>10}" for h in short))
    for n, m in sorted(r["motors"].items()):
        prof = profs[m["profile"]]
        miss = prof.missing_files(m.get("layers") or [])
        if miss:
            v = cfg.merge(*(cfg.load(f) for f in [prof.root / "layers" / x for x in
                         prof.common_layers + prof.layers + prof.option_files(m.get("layers") or [])]
                         if f.exists()))
        else:
            v = prof.full_values(m.get("layers") or [])
        def short_num(x):
            try:
                return f"{float(x):.6g}"
            except (TypeError, ValueError):
                return str(x)
        row = "".join(f"{short_num(v.get(k, '-')):>10}" for k in keys)
        flag = " ⚠️" if (miss or m.get("check")) else ""
        print(f"{n:>3} {m.get('joint',''):<20}{m['profile']:<19}{row}{flag}")
    print("\n⚠️ = 레이어 파일 없음(값 일부만 표시) 또는 확인 필요 메모")
    return 0


def cmd_firmware(a, profs, reg):
    if a.action == "update":
        fw = fwmod.download(fwmod.latest_release(a.board))
        print(f"✅ 최신 {fw.tag}: {fw.name} = {fw.version_hex}\n   {fw.path}")
    elif a.action == "releases":
        for r in fwmod.list_releases():
            names = ", ".join(x.get("name", "") for x in (r.get("assets") or [])) or "첨부파일 없음"
            print(f"   {r['tag_name']:<22}{(r.get('published_at') or '')[:10]}  {names}")
    elif a.action == "list":
        latest = fwmod.known_latest_version()
        print(f"마지막으로 확인한 최신 버전: {fwmod.fmt(latest)}")
        for pth in fwmod.local_candidates():
            print(f"   {pth}  {fwmod.fmt(fwmod.elf_version(pth))}")
    elif a.action == "info":
        print(f"{a.file}: {fwmod.fmt(fwmod.elf_version(Path(a.file)))}")
    return 0


def cmd_xbee(a, profs, reg):
    baud, values = xbee.inspect(a.port, a.baud)
    if baud is None:
        print("❌ 명령 모드 진입 실패 — 포트, 전원, API/투명 모드, 보드레이트 확인")
        return 2
    print(f"✅ {a.port} @ {baud} bps")
    for k, v in values.items():
        extra = f" ({xbee.BAUD_INDEX.get(v, '?')} bps)" if k == "BD" else ""
        print(f"   AT{k:<3} {xbee.LABELS[k]:<14} {v}{extra}")
    expect = dict(kv.split("=", 1) for kv in a.expect)
    problems = xbee.check(values, expect)
    for p in problems:
        print(f"   ❌ {p}")
    return 1 if problems else 0


# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="hospital", description="로봇 병원 2.0 — 액추에이터 세팅·검증·진단")
    ap.add_argument("--sim", action="store_true", help="하드웨어 없이 가상 모터로 연습")
    ap.add_argument("--sim-voltage", type=float, default=24.1, help=argparse.SUPPRESS)
    ap.add_argument("--sim-fault", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--registry", type=Path, default=HERE / "registry")
    ap.add_argument("--profiles", type=Path, default=HERE / "profiles")
    t = ap.add_argument_group("CAN 연결 (moteus_tool 과 같은 옵션)")
    t.add_argument("--fdcanusb")
    t.add_argument("--can-chan")
    t.add_argument("--can-iface")
    t.add_argument("--force-transport", choices=["fdcanusb", "pythoncan"])
    t.add_argument("--can-disable-brs", action="store_true")

    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profiles", help="프로파일과 선택 레이어 목록")

    s = sub.add_parser("show-profile", help="합쳐진 설정을 cfg 로 출력")
    s.add_argument("profile")
    s.add_argument("--firmware", help="이 펌웨어 버전 기준으로 변환해서 출력 (예: 0x010c 또는 268)")
    s.add_argument("--layer", action="append", default=[])

    s = sub.add_parser("setup", help="원클릭 세팅: 백업→최신 펌웨어→공통→캘리브→개별→검증→구동→기록")
    s.add_argument("--robot", dest="robot_map", help="robots.yaml 의 로봇 (예: gf3)")
    s.add_argument("--motor", type=int, help="모터 번호 (--robot 과 함께, CAN id 로도 사용)")
    s.add_argument("--id", type=int, help="CAN id")
    s.add_argument("--profile")
    s.add_argument("--layer", action="append", default=[], help="선택 레이어 (여러 번 가능)")
    s.add_argument("--tag", default="auto", help="명찰 번호. auto 면 새 번호 발급")
    s.add_argument("--tag-prefix", default="ACT")
    s.add_argument("--flash", help="'latest' 또는 .elf 경로 (지정하면 버전과 상관없이 업로드)")
    s.add_argument("--keep-firmware", action="store_true", help="최신 펌웨어 원칙 예외: 지금 버전 유지")
    s.add_argument("--offline", action="store_true", help="GitHub 확인 없이 캐시/Downloads 의 .elf 사용")
    s.add_argument("--factory-reset", action="store_true", help="conf default 로 초기화 후 시작")
    s.add_argument("--zero", action="store_true", help="외부 엔코더 영점 저장 (관절을 영점 자세에)")
    s.add_argument("--no-calibrate", action="store_true")
    s.add_argument("--no-move", action="store_true")
    s.add_argument("--force", action="store_true", help="기기가 거부한 키가 있어도 진행")
    s.add_argument("-y", "--yes", action="store_true", help="모든 확인 질문에 yes")
    s.add_argument("--where", help="대장에 적을 위치 (예: '아해 5 왼발'). --robot 쓰면 자동")
    s.add_argument("--motor-model", help="모터 모델 (예: MJ5208)")
    for f in ("kind", "controller", "project", "notes"):
        s.add_argument(f"--{f}")

    s = sub.add_parser("verify", help="기기 설정을 프로파일/대장과 비교 (읽기만)")
    s.add_argument("--id", type=int)
    s.add_argument("--tag")
    s.add_argument("--profile")
    s.add_argument("--layer", action="append", default=[])

    s = sub.add_parser("diag", help="여러 모터 한 번에 진단 (읽기만)")
    s.add_argument("--ids", help="예: 1-6 또는 1,2,5")
    s.add_argument("--robot", dest="robot_map", help="robots.yaml 로봇 전체 (예: gf3) — 지도와 설정 비교")
    s.add_argument("--min-voltage", type=float, default=22.0)
    s.add_argument("--project", help="대장에서 이 프로젝트의 명찰을 찾아 설정 비교까지")
    s.add_argument("--tag", help="id 하나일 때 대장 명찰")

    s = sub.add_parser("backup", help="현재 설정 덤프 저장")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--label", default="manual")

    s = sub.add_parser("restore", help="백업 덤프 되돌리기 (moteus_tool --restore-config)")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--file", required=True)
    s.add_argument("-y", "--yes", action="store_true")

    s = sub.add_parser("zero", help="외부 엔코더 영점 (기존 zero.sh 와 같은 동작)")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("-y", "--yes", action="store_true")

    s = sub.add_parser("devices", help="기기 대장")
    s.add_argument("action", choices=["list", "show", "set"])
    s.add_argument("tag", nargs="?")
    s.add_argument("fields", nargs="*", help="set: robot='아해 5 왼발' status=repair ...")
    s.add_argument("--project")
    s.add_argument("--status")
    s.add_argument("--last", type=int, default=10)

    s = sub.add_parser("map", help="로봇 모터 번호별 sign·감속비·PID 표")
    s.add_argument("robot_name")

    s = sub.add_parser("firmware", help="최신 펌웨어 확인·다운로드 (update / list / info / releases)")
    s.add_argument("action", choices=["update", "list", "info", "releases"])
    s.add_argument("file", nargs="?")
    s.add_argument("--board", help="r4 / c1 (릴리스에 보드별 파일이 있을 때)")

    s = sub.add_parser("xbee", help="XBee 설정 읽기 (AT 명령)")
    s.add_argument("--port", required=True)
    s.add_argument("--baud", type=int)
    s.add_argument("--expect", nargs="*", default=[], help="예: BD=7 DH=0 DL=0")
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    profs = load_all(a.profiles)
    reg = Registry(a.registry)
    handler = globals()["cmd_" + a.cmd.replace("-profile", "")]
    try:
        r = handler(a, profs, reg)
        if asyncio.iscoroutine(r):
            r = asyncio.run(r)
        return int(r or 0)
    except (urllib.error.URLError, urllib.error.HTTPError) as e:
        print(f"❌ GitHub 에 연결하지 못했습니다 ({e}).\n"
              "   인터넷·프록시 확인, 또는 이미 받아 둔 펌웨어로 진행: hospital firmware list / setup --offline")
        return 2
    except (LinkError, KeyError, RuntimeError, FileNotFoundError) as e:
        print(f"❌ {e}")
        return 2
    except KeyboardInterrupt:
        print("\n중단됨")
        return 130


if __name__ == "__main__":
    sys.exit(main())
