"""moteus 펌웨어 — 스튜디오 원칙: 항상 최신 펌웨어를 쓴다.

최신 버전은 GitHub mjbots/moteus 릴리스 중 태그가 'firmware' 로 시작하는 것에서 찾는다.
(같은 저장소에 python·rust 릴리스도 섞여 있어서 'latest' API 를 그대로 쓰면 안 됨)

내려받은 .elf 는 ~/.cache/robot-hospital/firmware/ 에 보관하고,
인터넷이 없는 현장에서는 이 캐시와 ~/Downloads 의 가장 새 .elf 를 쓴다.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

API = "https://api.github.com/repos/mjbots/moteus/releases?per_page=30"
# 펌웨어 릴리스 태그는 두 가지 형식이 쓰였다 (2026-12 git ls-remote 로 확인)
#   예전: 0.1-20250920        (스튜디오가 쓰던 263·268 시절)
#   현재: firmware/v1.2.1     (v1.0.0 부터)
# python/v1.1.3, rust/v0.5.5, cpp/v1.0.0 는 펌웨어가 아니므로 반드시 걸러낸다.
FW_TAG_RE = re.compile(r"^(firmware/|0\.1-\d{8}$)", re.I)
PRERELEASE_RE = re.compile(r"(-rc|rc\.|alpha|beta)", re.I)
# 보드 이름은 구분자로 둘러싸인 토큰일 때만 인정한다. 그냥 (r4|c1|...) 로 찾으면
# 커밋 SHA 안의 16진수(…4113c1a8…)를 보드 이름으로 착각해서 공용 .elf 를 놓친다.
BOARD_RE = re.compile(r"[-_](r4|r5|c1|n1|x1)(?=[-_.]|$)", re.I)
# 릴리스에는 펌웨어와 부트로더가 같이 들어 있다 (mjbots Discord #ibulltit 에서 확인한 실제 이름):
#   20260121-moteus-c37aeed0e617c2bbb261b592f16ef0d44f491e14.elf      ← 펌웨어
#   20260121-bootloader-c37aeed0e617c2bbb261b592f16ef0d44f491e14.elf  ← 부트로더
# 부트로더를 펌웨어로 올리면 안 되므로 이름으로 반드시 걸러낸다.
FIRMWARE_NAME_RE = re.compile(r"[-_]moteus[-_]", re.I)
NOT_FIRMWARE_RE = re.compile(r"(bootloader|bl[-_]|debug|symbols)", re.I)
CACHE = Path(os.environ.get("HOSPITAL_FW_CACHE", Path.home() / ".cache" / "robot-hospital" / "firmware"))
LOCAL_DIRS = [CACHE, Path.home() / "Downloads"]
DATE_RE = re.compile(r"^(\d{8})-moteus-")


@dataclass
class Firmware:
    path: Path | None
    name: str
    tag: str | None = None
    url: str | None = None
    version: int | None = None     # ELF 안의 펌웨어 버전 (기기 레지스터와 같은 숫자)

    @property
    def version_hex(self) -> str:
        return fmt(self.version)


def fmt(v) -> str:
    if v is None:
        return "?"
    if isinstance(v, str):
        v = parse_version(v)
        if v is None:
            return "?"
    v = int(v)
    # 스튜디오에서 부르는 십진수 번호(263, 268 …)도 같이 표시
    return f"0x{v:04x} ({v})" if v < 0x10000 else f"0x{v:06x} (v{v >> 16}.{(v >> 8) & 0xff}.{v & 0xff})"


def parse_version(v) -> int | None:
    if v is None:
        return None
    if isinstance(v, int):
        return v
    try:
        return int(str(v), 16) if str(v).lower().startswith("0x") else int(v)
    except ValueError:
        return None


def elf_version(path: Path) -> int | None:
    try:
        from moteus.moteus_tool import _read_elf
        return int(_read_elf(str(path), [".text"]).firmware_version)
    except Exception:
        return None


def pick_asset(assets: list[dict], board: str | None = None) -> dict | None:
    """릴리스의 .elf 중 알맞은 것. 보드를 지정했는데 그 보드 파일도 공용 파일도 없으면 None.

    보드별 .elf 가 따로 올라오는 릴리스에서 엉뚱한 보드 펌웨어를 올리면 안 되므로,
    '첫 번째 .elf' 같은 추측은 하지 않는다.
    """
    elfs = [a for a in assets if a.get("name", "").endswith(".elf")
            and not NOT_FIRMWARE_RE.search(a["name"])]
    if not elfs:
        return None
    named = [a for a in elfs if FIRMWARE_NAME_RE.search(a["name"])]
    if named:
        elfs = named
    generic = [a for a in elfs if not BOARD_RE.search(a["name"])]
    if board:
        for a in elfs:
            m = BOARD_RE.search(a["name"])
            if m and m.group(1).lower() == board.lower():
                return a
        return generic[0] if generic else None   # 보드 파일 없으면 공용만 허용
    if generic:
        return generic[0]
    return elfs[0] if len(elfs) == 1 else None


def _default_fetch(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "robot-hospital"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def list_releases(fetch=None) -> list[dict]:
    """펌웨어 릴리스 목록 (최신순). 첨부파일 이름을 눈으로 확인할 때 쓴다."""
    releases = (fetch or _default_fetch)(API)
    fw = [r for r in releases if FW_TAG_RE.match(str(r.get("tag_name", "")))]
    fw.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    return fw


def latest_release(board: str | None = None, fetch=None) -> Firmware:
    """GitHub 에서 최신 firmware 릴리스 .elf 정보. fetch 는 테스트용 주입."""
    releases = (fetch or _default_fetch)(API)
    fw = [r for r in releases
          if FW_TAG_RE.match(str(r.get("tag_name", "")))
          and not PRERELEASE_RE.search(str(r.get("tag_name", "")))
          and not r.get("prerelease") and not r.get("draft")]
    fw.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    if not fw:
        raise RuntimeError("GitHub 릴리스에서 펌웨어 릴리스를 찾지 못함 "
                           "(태그 형식이 또 바뀌었을 수 있음 — FW_TAG_RE 확인)")
    skipped = []
    for r in fw:
        a = pick_asset(r.get("assets") or [], board)
        if a:
            return Firmware(path=None, name=a["name"], tag=r["tag_name"], url=a["browser_download_url"])
        names = [x.get("name") for x in (r.get("assets") or [])]
        skipped.append(f"{r['tag_name']}: {', '.join(names) or '첨부파일 없음'}")
    raise RuntimeError(
        (f"'{board}' 보드에 맞는 .elf 를 찾지 못함. " if board else "펌웨어 .elf 를 찾지 못함. ")
        + "릴리스 첨부파일: " + " | ".join(skipped[:3])
        + "\n   → 맞는 파일 이름을 보고 profiles.yaml 의 board 를 고치거나 --flash 로 직접 지정하세요")


def download(fw: Firmware, cache: Path = CACHE) -> Firmware:
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / fw.name
    if not dest.exists():
        tmp = dest.with_suffix(".part")
        urllib.request.urlretrieve(fw.url, tmp)
        tmp.rename(dest)
    fw.path = dest
    fw.version = elf_version(dest)
    (cache / "latest.json").write_text(json.dumps(
        {"name": fw.name, "tag": fw.tag, "version": fw.version}, ensure_ascii=False), encoding="utf-8")
    return fw


def local_candidates(dirs: list[Path] = None) -> list[Path]:
    out = []
    for d in dirs or LOCAL_DIRS:
        if d.exists():
            out.extend(p for p in d.glob("*moteus*.elf") if DATE_RE.match(p.name))
    # 파일 이름 앞 날짜(YYYYMMDD) 기준 최신순
    return sorted(set(out), key=lambda p: p.name, reverse=True)


def local_latest(dirs: list[Path] = None) -> Firmware | None:
    c = local_candidates(dirs)
    if not c:
        return None
    meta = {}
    try:
        meta = json.loads((CACHE / "latest.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    tag = meta.get("tag") if meta.get("name") == c[0].name else None
    return Firmware(path=c[0], name=c[0].name, tag=tag, version=elf_version(c[0]))


def resolve(spec: str, board: str | None = None, online: bool = True, fetch=None) -> Firmware:
    """'latest' 또는 .elf 경로 → Firmware (파일까지 준비)."""
    if spec != "latest":
        p = Path(spec).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"펌웨어 파일 없음: {p}")
        return Firmware(path=p, name=p.name, version=elf_version(p))
    err = None
    if online:
        try:
            return download(latest_release(board, fetch))
        except Exception as e:  # 현장 오프라인 → 캐시 사용
            err = e
    fw = local_latest()
    if fw:
        if err:
            print(f"   ⚠️  온라인 확인 실패({err.__class__.__name__}) — 캐시/Downloads 의 {fw.name} 사용")
        return fw
    raise RuntimeError("최신 펌웨어를 찾지 못함 — 인터넷 연결 후 'hospital firmware update' 를 한 번 실행하세요")


def known_latest_version() -> int | None:
    """네트워크 없이 마지막으로 확인한 최신 버전 (diag 용)."""
    try:
        return parse_version(json.loads((CACHE / "latest.json").read_text(encoding="utf-8")).get("version"))
    except Exception:
        fw = local_latest()
        return fw.version if fw else None
