"""모터 한 대와 대화하는 통로.

RealLink : 실제 moteus (fdcanusb / pi3hat / socketcan) — moteus 파이썬 라이브러리 사용
SimLink  : 하드웨어 없이 도구를 연습·테스트하는 가상 모터 (--sim)

flash 와 calibrate 는 검증된 공식 moteus_tool 을 그대로 호출한다.
설정 쓰기는 moteus_tool --write-config 대신 여기서 직접 한 줄씩 보내고,
거부된 줄이 있으면 실패로 처리한다. (moteus_tool 은 거부된 줄을 출력만 하고 성공으로 끝난다.)
"""
from __future__ import annotations

import argparse
import asyncio
import math
import re
import shlex
import subprocess
import sys


class LinkError(RuntimeError):
    pass


class BaseLink:
    can_id: int

    async def command(self, line: str) -> str: ...
    async def status(self) -> dict: ...
    async def move(self, velocity: float, max_torque: float, seconds: float) -> list[dict]: ...
    async def stop(self) -> None: ...
    def tool(self, *args: str) -> int: ...

    # ---- 공통 동작 ------------------------------------------------------
    async def conf_get(self, key: str) -> str | None:
        try:
            out = await self.command(f"conf get {key}")
        except LinkError:
            return None
        return out.strip().splitlines()[-1].strip() if out.strip() else None

    async def conf_enumerate(self) -> dict[str, str]:
        out = await self.command("conf enumerate")
        values = {}
        for line in out.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                values[parts[0]] = parts[1]
        return values

    async def apply(self, values: dict[str, str]) -> list[str]:
        """conf set 을 보내고 거부된 줄 목록을 돌려준다. 저장(conf write)은 하지 않는다."""
        rejected = []
        for k, v in values.items():
            try:
                await self.command(f"conf set {k} {v}")
            except LinkError:
                rejected.append(f"conf set {k} {v}")
        return rejected

    async def conf_write(self) -> None:
        await self.command("conf write")

    async def read_external_raw(self) -> int:
        await self.command("tel fmt motor_position 1")
        out = await self.command("tel get motor_position")
        await self.command("tel fmt motor_position 0")
        await self.command("tel stop")
        m = re.search(r"sources\.1\.raw\s+(-?\d+)", out)
        if not m:
            raise LinkError("외부 엔코더(sources.1.raw) 값을 읽지 못함 — 엔코더 연결 확인")
        return int(m.group(1))


# ---------------------------------------------------------------------------
class RealLink(BaseLink):
    def __init__(self, can_id: int, transport_argv: list[str]):
        import moteus  # 지연 import: --sim 만 쓸 때는 필요 없음
        self.moteus = moteus
        self.can_id = can_id
        self.transport_argv = transport_argv
        p = argparse.ArgumentParser()
        moteus.make_transport_args(p)
        targs = p.parse_args(transport_argv)
        try:
            self.transport = moteus.get_singleton_transport(targs)
        except RuntimeError as e:
            raise LinkError("CAN 어댑터를 찾지 못함 — fdcanusb USB 연결 / --fdcanusb /dev/ttyACM0 / "
                            "--can-chan can0 확인. 연습만 하려면 --sim\n   (" + str(e)[:160] + ")") from e
        self.controller = moteus.Controller(id=can_id, transport=self.transport)
        self.stream = moteus.Stream(self.controller)
        self._ready = False

    async def _prepare(self):
        if not self._ready:
            await self.stream.write_message(b"tel stop")
            await asyncio.sleep(0.05)
            await self.stream.flush_read()
            self._ready = True

    async def command(self, line: str) -> str:
        await self._prepare()
        try:
            out = await asyncio.wait_for(self.stream.command(line.encode("latin1")), timeout=3.0)
        except self.moteus.CommandError as e:
            raise LinkError(str(e)) from e
        except asyncio.TimeoutError as e:
            raise LinkError(f"응답 없음 (id {self.can_id}): {line}") from e
        return out.decode("latin1")

    async def status(self) -> dict:
        m = self.moteus
        regs = {
            m.Register.MODE: m.INT8,
            m.Register.FAULT: m.INT8,
            m.Register.VOLTAGE: m.F32,
            m.Register.TEMPERATURE: m.F32,
            m.Register.MOTOR_TEMPERATURE: m.F32,
            m.Register.POSITION: m.F32,
            m.Register.FIRMWARE_VERSION: m.INT32,
        }
        try:
            r = await asyncio.wait_for(self.controller.custom_query(regs), timeout=1.0)
        except asyncio.TimeoutError as e:
            raise LinkError(f"id {self.can_id} 응답 없음 — 전원, CAN 배선, ID, 종단저항 확인") from e
        v = r.values
        fw = v.get(m.Register.FIRMWARE_VERSION)
        return {
            "mode": int(v.get(m.Register.MODE, -1)),
            "fault": int(v.get(m.Register.FAULT, 0)),
            "voltage": float(v.get(m.Register.VOLTAGE, math.nan)),
            "temperature": float(v.get(m.Register.TEMPERATURE, math.nan)),
            "motor_temperature": float(v.get(m.Register.MOTOR_TEMPERATURE, math.nan)),
            "position": float(v.get(m.Register.POSITION, math.nan)),
            "firmware": f"0x{int(fw):04x}" if fw is not None else None,
        }

    async def move(self, velocity: float, max_torque: float, seconds: float) -> list[dict]:
        """tview 의 'd pos nan <v> <torque>' 와 같은 동작을 seconds 동안."""
        samples = []
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while loop.time() < end:
            r = await self.controller.set_position(
                position=math.nan, velocity=velocity, maximum_torque=max_torque, query=True)
            v = r.values
            samples.append({
                "mode": int(v.get(self.moteus.Register.MODE, -1)),
                "fault": int(v.get(self.moteus.Register.FAULT, 0)),
                "position": float(v.get(self.moteus.Register.POSITION, math.nan)),
                "torque": float(v.get(self.moteus.Register.TORQUE, math.nan)),
            })
            await asyncio.sleep(0.02)
        await self.stop()
        return samples

    async def stop(self) -> None:
        await self.controller.set_stop()

    def release(self) -> None:
        """moteus_tool 이 같은 fdcanusb 포트를 열 수 있도록 연결을 닫는다."""
        if self.transport is None:
            return
        try:
            self.transport.close()
        except Exception:
            pass
        import moteus.transport_factory as tf
        tf.GLOBAL_TRANSPORT = None
        self.transport = None

    def reopen(self) -> None:
        if self.transport is not None:
            return
        p = argparse.ArgumentParser()
        self.moteus.make_transport_args(p)
        self.transport = self.moteus.get_singleton_transport(p.parse_args(self.transport_argv))
        self.controller = self.moteus.Controller(id=self.can_id, transport=self.transport)
        self.stream = self.moteus.Stream(self.controller)
        self._ready = False

    def tool(self, *args: str) -> int:
        self.release()
        try:
            return self._tool(*args)
        finally:
            self.reopen()

    def _tool(self, *args: str) -> int:
        cmd = [sys.executable, "-m", "moteus.moteus_tool", "--target", str(self.can_id),
               *self.transport_argv, *args]
        print("  $", " ".join(shlex.quote(c) for c in cmd))
        return subprocess.call(cmd)


# ---------------------------------------------------------------------------
class SimLink(BaseLink):
    """가상 moteus. 실제 펌웨어처럼 conf write 를 안 하면 전원 재투입 시 값이 사라진다."""

    LATEST = 0x010d
    REJECT = {"servo.i_gain", "servo.pwm_comp_off", "servo.pwm_comp_mag", "servo.pwm_scale"}

    def __init__(self, can_id: int = 1, firmware: str = "0x010c", voltage: float = 24.1,
                 fault: int = 0, motor_temperature: float = 27.0, broken_encoder: bool = False):
        self.can_id = can_id
        self.firmware = firmware
        self.flash_cfg = {"id.id": str(can_id), "servo.pid_position.kp": "4",
                          "motor_position.sources.1.offset": "0"}
        self.ram = dict(self.flash_cfg)
        self.voltage = voltage
        self.fault = fault
        self.motor_temperature = motor_temperature
        self.broken_encoder = broken_encoder
        self.calibrated = False
        self.position = 0.0
        self.log: list[str] = []

    async def command(self, line: str) -> str:
        self.log.append(line)
        p = line.split()
        if p[:2] == ["conf", "set"]:
            if p[2] in self.REJECT:
                raise LinkError(f"ERR unknown config {p[2]}")
            self.ram[p[2]] = " ".join(p[3:])
            return ""
        if p[:2] == ["conf", "get"]:
            if p[2] not in self.ram:
                raise LinkError("ERR unknown")
            return self.ram[p[2]] + "\n"
        if p[:2] == ["conf", "write"]:
            self.flash_cfg = dict(self.ram)
            return ""
        if p[:2] == ["conf", "default"]:
            self.ram = {"id.id": self.ram.get("id.id", "1")}
            return ""
        if p[:2] == ["conf", "enumerate"]:
            return "".join(f"{k} {v}\n" for k, v in sorted(self.ram.items()))
        if p[:2] == ["tel", "get"]:
            if self.broken_encoder:
                return "motor_position.sources.0.raw 12\n"
            return "motor_position.sources.0.raw 12\nmotor_position.sources.1.raw 1834\n"
        if p[0] == "tel":
            return ""
        raise LinkError(f"ERR {line}")

    def power_cycle(self):
        self.ram = dict(self.flash_cfg)

    async def status(self) -> dict:
        return {"mode": 1 if self.fault else 0, "fault": self.fault, "voltage": self.voltage,
                "temperature": 31.5, "motor_temperature": self.motor_temperature,
                "position": self.position, "firmware": self.firmware}

    async def move(self, velocity, max_torque, seconds):
        steps = max(1, int(seconds / 0.02))
        out = []
        for _ in range(steps):
            self.position += velocity * 0.02
            out.append({"mode": 10, "fault": self.fault, "position": self.position, "torque": 0.05})
        return out

    async def stop(self):
        return None

    def tool(self, *args: str) -> int:
        print("  (sim) moteus_tool", " ".join(args))
        if "--flash" in args:
            self.firmware = f"0x{self.LATEST:04x}"
        if "--calibrate" in args:
            self.calibrated = True
            self.ram["motor.poles"] = "14"
        return 0
