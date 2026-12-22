"""Build, validate and install Rosette packages. Runs outside the desktop process."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

INDEX = "Rosette.files.json"
PROGRAM = "Rosette.exe"
LIMIT = 400_000_000
BLOCK = 128 * 1024
REQUIRED = {PROGRAM, "Engine/VERSION", "Engine/desktop.py", "Engine/updater.py",
            "Engine/runtime/python.exe", "Engine/runtime/python312.zip"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def index(version, files):
    return json.dumps({"format": 1, "version": version, "files": files},
                      sort_keys=True, indent=2).encode("utf-8") + b"\n"


def safe_name(name):
    parts = name.split("/")
    return (name in {PROGRAM, "README.md", "docs/guide.md", "docs/flow-dark.png", "docs/flow-light.png"} or
            (parts[0] in {"Engine", "Licenses"} and len(parts) > 1 and
             all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", p) and
                 not p.endswith(".") and not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", p.split(".")[0])
                 for p in parts)))


def parse_index(raw, version):
    info = json.loads(raw)
    require(info["format"] == 1 and info["version"] == version, "版本清单不匹配")
    files = info["files"]
    require(REQUIRED <= files.keys() and len(files) <= 2000, "程序清单不完整")
    require(len({name.casefold() for name in files}) == len(files), "文件名重复")
    for name, sha in files.items():
        require(safe_name(name) and re.fullmatch("[0-9a-f]{64}", sha), "文件清单无效")
    return files


def binary_patch(old, new):
    # The compressed .NET assemblies move when Rosette.dll changes size.
    # After a shift, re-synchronise on a matching block, then continue linearly.
    offsets = {old[i:i+32]: i for i in range(0, len(old), BLOCK)}
    recipe, literals = [], bytearray()
    at = start = 0
    while at < len(new):
        source = offsets.get(new[at:at+32])
        if source is not None and new[at:at+BLOCK] == old[source:source+BLOCK]:
            if start < at:
                literals.extend(new[start:at])
                recipe.append([-1, at-start])
            length = min(BLOCK, len(new)-at)
            if recipe and recipe[-1][0] >= 0 and sum(recipe[-1]) == source:
                recipe[-1][1] += length
            else:
                recipe.append([source, length])
            at += length
            start = at
        else:
            at += 1
    if start < at:
        literals.extend(new[start:])
        recipe.append([-1, at-start])
    return recipe, literals


def reconstruct(old, recipe, literals):
    result = bytearray()
    pos = 0
    for offset, size in recipe:
        require(size > 0 and len(result)+size <= LIMIT, "增量数据过大")
        if offset == -1:
            require(pos+size <= len(literals), "增量数据不完整")
            result.extend(literals[pos:pos+size])
            pos += size
        else:
            require(0 <= offset <= len(old)-size, "旧版本数据不匹配")
            result.extend(old[offset:offset+size])
    require(pos == len(literals), "增量长度不匹配")
    return result


def make_delta(previous, portable, directory):
    with zipfile.ZipFile(previous) as old, zipfile.ZipFile(portable) as new:
        version = old.read("Rosette/Engine/VERSION").decode("ascii").strip()
        require(re.fullmatch(r"\d+\.\d+\.\d+", version), "旧版本号无效")
        path = directory / f"Rosette-from-v{version}-Windows-x64.delta.zip"
        raw = new.read("Rosette/"+INDEX)
        files = json.loads(raw)["files"]
        base = old.read("Rosette/"+PROGRAM)
        recipe, data = binary_patch(base, new.read("Rosette/"+PROGRAM))
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            z.writestr(INDEX, raw)
            z.writestr("patch.json", json.dumps({"from": version, "base": digest(base), "recipe": recipe}))
            z.writestr("program.bin", data)
            known = set(old.namelist())
            for name, sha in files.items():
                key = "Rosette/"+name
                if name != PROGRAM and (key not in known or digest(old.read(key)) != sha):
                    z.writestr(key, new.read(key))
    return path


def local_file(root, name):
    path = root / name
    for part in (path, *path.parents):
        if part == root:
            break
        require(not part.is_symlink() and not (hasattr(part, "is_junction") and part.is_junction()), "程序目录含有重定向路径")
    return path


def read_package(root, package, sha, version, stage=None):
    """Only materialise indexed files. Verify outer digest and every reconstructed byte."""
    with package.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == sha, "下载文件校验失败")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            names = set(z.namelist())
            require(len(names) == len(z.infolist()) and sum(i.file_size for i in z.infolist()) <= LIMIT,
                    "更新包目录异常")
            delta = "patch.json" in names
            raw = z.read(("" if delta else "Rosette/")+INDEX)
            files = parse_index(raw, version)
            remaining = LIMIT
            if delta:
                patch = json.loads(z.read("patch.json"))
                require((root/"Engine/VERSION").read_text("ascii").strip() == patch["from"], "增量版本不匹配")
            for name, expected in files.items():
                key = "Rosette/"+name
                if delta and name == PROGRAM:
                    old = local_file(root, name).read_bytes()
                    require(digest(old) == patch["base"], "主程序与增量基准不一致")
                    data = reconstruct(old, patch["recipe"], z.read("program.bin"))
                elif delta and key not in names:
                    data = local_file(root, name).read_bytes()
                else:
                    data = z.read(key)
                remaining -= len(data)
                require(remaining >= 0 and digest(data) == expected, "文件校验未通过 "+name)
                if name == "Engine/VERSION":
                    require(data.decode("ascii").strip() == version, "引擎版本不匹配")
                if stage is not None:
                    dest = stage/name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
            if stage is not None:
                (stage/INDEX).write_bytes(raw)
            return files


def probe(root, version):
    result = subprocess.run([str(root/PROGRAM), "--update-check", version], cwd=root,
                            timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0, "新版启动检查未通过")


def install(root, package, sha, version, check=probe):
    """Never move data, installed.flag, user workspaces or the containing directory."""
    require(not (root/".git").exists(), "开发目录请使用源码构建")
    before = local_file(root, "Engine/VERSION").read_text("ascii").strip()
    require(tuple(map(int, before.split("."))) < tuple(map(int, version.split("."))), "仅支持升级")
    previous = parse_index(local_file(root, INDEX).read_bytes(), before)
    work = root/".rosette-update"
    work.mkdir()   # Never overwrite an interrupted transaction's backup.
    backup, stage = work/"backup", work/"stage"
    changed = []
    retain = False
    try:
        files = read_package(root, package, sha, version, stage)
        plan = []
        for name in sorted(previous.keys() | files.keys()) + [INDEX]:
            dest = local_file(root, name)
            if dest.exists():
                with dest.open("rb") as handle:
                    current = hashlib.file_digest(handle, "sha256").hexdigest()
                if current == files.get(name):
                    continue
                require(name == INDEX or (name in previous and current == previous[name]),
                        "保留用户修改的文件 "+name)
                saved = backup/name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dest, saved)
            plan.append(name)
        (work/"changes.json").write_text(json.dumps(plan), encoding="utf-8")
        try:
            for name in plan:
                dest = root/name
                source = stage/name
                if source.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(source, dest)
                elif dest.exists():
                    dest.unlink()
                changed.append(name)
            check(root, version)
        except Exception:
            failed = []
            for name in reversed(changed):
                try:
                    if (backup/name).exists():
                        os.replace(backup/name, root/name)
                    else:
                        (root/name).unlink(missing_ok=True)
                except OSError:
                    failed.append(name)
            if failed:
                retain = True
                raise RuntimeError("还原受阻，备份保留在 "+str(backup))
            raise
    finally:
        if not retain:
            shutil.rmtree(work, ignore_errors=True)


def sync_version(root, version):
    if not (root/"installed.flag").is_file():
        return
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Rosette"
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE | view) as reg:
                if Path(winreg.QueryValueEx(reg, "InstallLocation")[0]) == root:
                    winreg.SetValueEx(reg, "DisplayVersion", 0, winreg.REG_SZ, version)
        except OSError:
            pass


def after_exit(root, package, sha, version, pid):
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    parent = kernel.OpenProcess(0x100000, False, int(pid))
    if parent:
        try:
            require(kernel.WaitForSingleObject(parent, 60000) == 0, "等待退出超时")
        finally:
            kernel.CloseHandle(parent)
    ctypes.set_last_error(0)
    gate = kernel.CreateMutexW(None, False, r"Local\Rosette-Studio")
    exists = ctypes.get_last_error() == 183
    try:
        require(gate and not exists, "Rosette 仍在运行")
        install(root, package, sha, version)
        sync_version(root, version)
    finally:
        if gate:
            kernel.CloseHandle(gate)


if __name__ == "__main__":
    action, folder, archive, sha, target, *extra = sys.argv[1:]
    root, package = Path(folder).resolve(), Path(archive).resolve()
    try:
        if action == "verify":
            read_package(root, package, sha, target)
        elif action == "apply":
            after_exit(root, package, sha, target, *extra)
            (package.parent/"result.txt").write_text("已更新到 Rosette "+target, encoding="utf-8")
            try:
                package.unlink(missing_ok=True)
            except OSError:
                pass
        else:
            raise ValueError("未知操作")
    except Exception as exc:
        if action == "apply":
            (package.parent/"result.txt").write_text("更新未完成，"+str(exc), encoding="utf-8")
        else:
            print(str(exc), file=sys.stderr)
        sys.exit(1)
