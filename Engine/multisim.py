"""Multisim adapter. Approvals fix both the stimulus sweep and the voltage test."""
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
from contextlib import contextmanager
from pathlib import Path

import integrations as it
import runner
from team import require, text

FILES = ("circuit.ms14", "circuit.cir", "data.csv", "result.raw", "run.log",
         "circuit.layout-validation.json", "verification.json")
NODE = r"(?:0|[a-zA-Z][a-zA-Z0-9_]{0,22}|[1-9]\d{0,5})"
NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?"
SCALES = {"":1, "t":1e12, "g":1e9, "meg":1e6, "k":1e3, "m":1e-3,
          "u":1e-6, "n":1e-9, "p":1e-12, "f":1e-15}
LOCK = threading.Lock()


class CircuitError(ValueError):
    """An engineer can correct this issue in the assigned circuit."""


def number(value):
    m = re.fullmatch(f"({NUMBER})(meg|[tgkmunpf])?", value, re.I | re.ASCII)
    require(m and len(value) <= 30, "数值格式不支持 · " + value[:32])
    result = float(m[1]) * SCALES[(m[2] or "").lower()]
    require(math.isfinite(result) and abs(result) <= 1e12, "数值超出范围")
    return result


def profile(data):
    require(isinstance(data, dict) and set(data) in ({"command","node","metric","low","high"},
                                                     {"command","node","metric","low","high","requirement"}),
            "请选择仿真方式、测量节点、统计量和电压上下限")
    fields = {k:text(v, 100) for k,v in data.items()}
    if "requirement" in fields:
        require(re.fullmatch(r"R[1-9][0-9]{0,2}",fields["requirement"]),"请选择有效的工具测量需求")
    cmd = fields["command"].lower().split()
    if len(cmd) == 5 and cmd[0] == "dc":
        require(re.fullmatch(r"[vi][a-z0-9_]{1,20}",cmd[1]), "直流扫描需要电源编号，如 V1")
        start, stop, step = map(number,cmd[2:])
        require(step and 1 <= (stop-start)/step <= 9999, "直流扫描方向有误或超过 1 万个点")
    elif len(cmd) == 3 and cmd[0] == "tran":
        step, stop = map(number,cmd[1:])
        require(1e-12 <= step <= stop <= 60 and stop/step <= 10000, "瞬态分析限 60 秒、1 万个步长")
    else:
        require(cmd == ["op"], "支持 op、dc V1 0 5 0.1 或 tran 1u 2m")
    require(re.fullmatch(NODE,fields["node"],re.ASCII) and fields["node"] != "0", "请填写非地节点名，如 vout")
    require(fields["metric"] in ("last","min","max","mean","pp"), "请选择有效的电压统计量")
    require(all(re.fullmatch(NUMBER,fields[k]) for k in ("low","high")) and
            -1e12 <= float(fields["low"]) <= float(fields["high"]) <= 1e12, "请核对电压上下限，单位为 V")
    fields["command"] = " ".join(cmd)
    return fields


def policy(p, selections):
    names = {k for t in p["nodes"][1:-1] for k in t["paths"] if k.lower().endswith(".cir")}
    require(isinstance(selections,dict) and 1 <= len(names) <= 4 and names == set(selections),
            "请为每个 .cir 文件设置测量条件，每轮最多 4 个电路")
    rows={k:profile(v) for k,v in selections.items()}
    requirements={r["id"]:r for r in p.get("requirements",[])}
    for path,row in rows.items():
        key=row.get("requirement")
        if not key:continue
        requirement=requirements.get(key)
        require(requirement and requirement["method"]=="tool" and requirement["owner"] in {
            n["id"] for n in p["nodes"][1:-1] if path in n["paths"]} and path in requirement["evidence"],
            "Multisim 量测须绑定归属该电路的 tool 验收项")
    return rows


def requested(p):
    return any("multisim" in m.get("tool","").casefold() for m in p.get("modules",[]))


def proposal(task):
    match = re.search(r"Multisim\s*\[([^\]\n]{1,200})\]",task["check"],re.I)
    if not match:
        return {}
    parts = match[1].split("|")
    if len(parts) != 5:
        return {}
    try:
        return profile(dict(zip(("command","node","metric","low","high"),parts)))
    except ValueError:
        return {}


def parse(body, test):
    """Rebuild a closed SPICE subset. No user directives, files, models or scripts."""
    refs, nodes, lines = set(), {}, ["* Rosette circuit"]
    ended = False
    require(isinstance(body,str) and len(body) <= 16000, "请将网表限制在 1.6 万字符内")
    for index, raw in enumerate(body.splitlines(),1):
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        require(not ended, ".end 后不能包含电路或指令")
        if line.lower() == ".end":
            ended = True
            continue
        error = f"第 {index} 行需要 R、L、C、V 或 I 元件，禁止控制指令和外部模型"
        require(line.isascii() and len(line) <= 240, error)
        cols = line.split(maxsplit=3)
        require(len(cols) == 4 and re.fullmatch(r"[RLCVI][A-Za-z0-9_]{1,20}",cols[0],re.I), error)
        ref, a, b, value = cols
        ref = ref.upper()
        require(ref not in refs and len(refs) < 40, f"{ref} 编号重复或超过 40 个元件")
        refs.add(ref)
        a,b = a.lower(), b.lower()
        require(a != b, f"{ref} 两脚短接")
        for net in (a,b):
            require(re.fullmatch(NODE,net) and net not in ("in","out","time","frequency"), f"{ref} 节点名不适用，请使用 vin、vout 和 0 等名称")
            nodes[net] = nodes.get(net,0)+1
        if ref[0] in "RLC":
            require(number(value) > 0, ref+" 的参数应大于 0")
        else:
            pulse = re.fullmatch(r"(pulse|sin)\s*\(([^()]+)\)",value,re.I)
            if pulse:
                args = pulse[2].split()
                kind = pulse[1].upper()
                require(len(args) == (7 if kind == "PULSE" else 3), ref+" 的波形参数不完整")
                values = [number(x) for x in args]
                if kind == "PULSE":
                    require(values[2] >= 0 and min(values[3:]) > 0 and sum(values[3:6]) <= values[6], "请核对脉冲时间参数")
                else:
                    require(values[2] > 0, "频率须为正数")
                value = kind+"("+" ".join(args)+")"
            else:
                value = re.sub(r"^dc\s+","",value,flags=re.I)
                number(value)
                value = "DC "+value
        lines.append(" ".join((ref,a,b,value)))
    require("0" in nodes and any(x[0] in "VI" for x in refs), "网表需要地节点 0 和独立电源")
    require(all(n >= 2 for n in nodes.values()), "存在仅连接一个引脚的节点，请检查断线或节点拼写")
    require(test["node"].lower() in nodes, "找不到约定的测量节点 "+test["node"])
    cmd = test["command"].split()
    require(cmd[0] != "dc" or cmd[1].upper() in refs, "找不到约定的扫描电源")
    return "\n".join([*lines,".end",""]),len(refs)


def environment():
    """Read only recognized local adapter paths. Never run a configured MCP command line."""
    cfg = Path(os.getenv("CODEX_HOME", Path.home()/".codex"))/"config.toml"
    try:
        server = tomllib.loads(cfg.read_text("utf-8-sig"))["mcp_servers"]["multisim"]
        if not isinstance(server,dict) or server.get("enabled") is False:
            server = {}
    except (OSError, ValueError, KeyError, TypeError):
        server = {}
    env = server.get("env",{})
    if not isinstance(env,dict):
        env = {}
    base = Path(os.getenv("LOCALAPPDATA",Path.home()))/"Rosette"/"Adapters"/"multisim-1.3.2"
    python = base/"python.exe"
    if not python.is_file():
        python = Path(str(server.get("command","")))
    require(python.is_absolute() and python.name.lower()=="python.exe" and python.is_file(),
            "未找到 32 位 Python，请在本机配置 multisim-mcp")
    for module in ("multisim_mcp","win32com"):
        file = python.parent/"Lib"/"site-packages"/module/"__init__.py"
        try:
            with file.open("rb") as f:
                f.read(1)
        except OSError as exc:
            raise ValueError("无法读取本机自动化组件 "+module+"，请检查 32 位运行环境") from exc
    settings = {}
    for key, filename in (("EWD","ewd.js"),("EWE","ewe.js"),("TEMPLATE_DIR","")):
        name = "MULTISIM_MCP_"+key
        path = Path(str(os.environ.get(name) or env.get(name,"")))
        require(path.is_absolute() and (path.is_file() and path.name.lower()==filename if filename else
                (path/"local-pack-manifest.json").is_file()), "请检查本机 Multisim 组件 · "+name)
        settings[name] = str(path)
    require(shutil.which("node.exe"), "请将 Node.js 加入系统 PATH")
    return python,settings


def status(exe):
    try:
        require(Path(exe).name.lower()=="multisim.exe" and Path(exe).is_file(), "请先定位 Multisim.exe")
        python,_ = environment()
        return dict(available=True, python=str(python), message="已找到本机接口，运行时核对许可和元件库")
    except (OSError, ValueError) as exc:
        return dict(available=False, message=str(exc))


def bridge(request, token, notify, out):
    python, settings = environment()
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("MULTISIM_", "NODE_", "PYTHON"))}
    env.update(settings, MULTISIM_MCP_EXPERIMENT_BACKEND="multisim", MULTISIM_MCP_WORKDIR=str(out/"spice"))
    if " " in str(out) and os.name == "nt":
        import ctypes
        short = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(out), short, len(short)):
            env["MULTISIM_MCP_WORKDIR"] = str(Path(short.value)/"spice")
    require(" " not in env["MULTISIM_MCP_WORKDIR"], "Multisim 的临时目录不能有空格，请设置无空格的本机临时目录")
    args = [str(python),"-I","-X","utf8","-B","-u",str(Path(__file__).with_name("multisim_worker.py").resolve())]
    log = out/"bridge.log"
    with (out/"request.json").open("w+b") as src, log.open("wb") as dst, log.open("rb") as events:
        src.write(json.dumps(request).encode())
        src.seek(0)
        require(not token.is_set(), "已停止")
        proc = subprocess.Popen(args, cwd=out, env=env, stdin=src, stdout=dst, stderr=subprocess.STDOUT, creationflags=runner.HIDDEN)
        last = None
        try:
            start = time.monotonic()
            while True:
                finished = proc.poll() is not None
                require(not token.is_set(), "已停止")
                require(time.monotonic()-start < 160 and log.stat().st_size < 1000000, "Multisim 响应超时或日志过长，请检查许可和弹窗")
                while True:
                    pos = events.tell()
                    raw = events.readline()
                    if not raw.endswith(b"\n"):
                        events.seek(pos)
                        break
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(row,dict):
                        continue
                    if "stage" in row:
                        notify("Multisim · "+str(row["stage"])[:80])
                    if "result" in row:
                        last = row["result"]
                if finished:
                    break
                token.wait(.15)
        finally:
            runner.stop_process(proc)
    require(proc.returncode == 0 and isinstance(last,dict), "Multisim 组件未返回结果，请检查本机自动化环境")
    if last.get("error"):
        message = runner.short_error(last["error"])
        if last.get("design"):
            raise CircuitError(message)
        raise ValueError(message)
    return last


def measure(path, count, test):
    require(type(count) is int and 0 < count <= 100000 and path.stat().st_size <= 12000000, "采样点数或数据文件大小异常")
    with path.open(encoding="utf-8-sig",newline="") as f:
        rows = csv.reader(f)
        labels = [c.casefold() for c in next(rows,[])]
        target = "v("+test["node"].lower()+")"
        require(labels.count(target) == 1, "数据中未找到唯一的 "+target)
        col = labels.index(target)
        x,y = [],[]
        for row in rows:
            require(len(row) == len(labels) and len(y) < count, "仿真数据行不完整或超出报告点数")
            values = list(map(float,row))
            require(all(math.isfinite(n) and abs(n) < 1e100 for n in values), "仿真数据中存在异常值")
            x.append(values[0])
            y.append(values[col])
    require(len(y) == count, "CSV 采样点数量与 Multisim 报告不一致")
    cmd = test["command"].split()
    if cmd[0] == "dc":
        start,stop,step = map(number,cmd[2:])
        require(count == 1 + math.floor((stop-start)/step + 1e-8) and
                all(math.isclose(v,start+i*step,rel_tol=1e-6,abs_tol=abs(step)*1e-6) for i,v in enumerate(x)),
                "直流扫描缺少数据或扫描范围不符")
    elif cmd[0] == "tran":
        require(count >= 2 and all(b >= a for a,b in zip(x,x[1:])) and
                math.isclose(x[-1],number(cmd[-1]),rel_tol=1e-5), "瞬态仿真未覆盖约定时间")
    else:
        require(count == 1, "工作点仿真数据异常")
    v = {"min":min(y),"max":max(y),"last":y[-1],"mean":math.fsum(y)/count,"pp":max(y)-min(y)}[test["metric"]]
    ok = float(test["low"]) <= v <= float(test["high"])
    label = {"min":"最小值","max":"最大值","last":"末值","mean":"采样均值","pp":"峰峰值"}[test["metric"]]
    summary = f"{test['node']} {label} {v:.7g} V · 要求 {test['low']} 至 {test['high']} V · {count} 点"
    stride = max(1,math.ceil(count/240))
    trace = [[x[i],y[i]] for i in range(0,count-1,stride)] + [[x[-1],y[-1]]]
    return dict(value=v, summary=summary, exit=0 if ok else 1, trace=trace)


@contextmanager
def exclusive(token):
    """Serialize COM access across project workers, manual runs and desktop instances."""
    while not LOCK.acquire(timeout=.15):
        require(not token.is_set(), "已停止")
    try:
        require(not token.is_set(),"已停止")
        if os.name != "nt":
            yield
            return
        import msvcrt
        lock = Path(os.getenv("LOCALAPPDATA",Path.home()))/"Rosette"/"Adapters"/"Multisim.lock"
        lock.parent.mkdir(parents=True,exist_ok=True)
        with lock.open("a+b") as handle:
            handle.seek(0)
            start = time.monotonic()
            while True:
                try:
                    msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    require(not token.wait(.25),"已停止")
                    require(time.monotonic()-start < 180,"另一窗口正在使用 Multisim，请稍后重试")
            yield
    finally:
        LOCK.release()


def run(body, test, exe, root, token, notify):
    test = profile(test)
    try:
        source, count = parse(body,test)
    except ValueError as exc:
        raise CircuitError(str(exc)) from exc
    require(exe, "请在「软件支持」中检查 Multisim 与本机自动化组件")
    notify("Multisim · 等待独占仿真接口")
    with exclusive(token):
        with tempfile.TemporaryDirectory(prefix="RoseSim-") as tmp:
            out = Path(tmp)
            info = bridge(dict(body=source,command=test["command"],exe=exe),token,notify,out)
            require(not token.is_set(), "已停止")
            require(info.get("pins") == count*2, "原理图引脚回读不完整")
            require((out/"circuit.cir").read_text("utf-8-sig").strip() == source.strip(), "仿真输入与原理图来源不符")
            with (out/"circuit.ms14").open("rb") as f:
                require(f.read(36) == b"MSMCompressedElectronicsWorkbenchXML", "原理图格式异常")
            outcome = measure(out/"data.csv",info.get("count"),test)
            image = out/"schematic.png"
            if info.get("preview"):
                with image.open("rb") as png:
                    info["preview"] = png.read(8) == b"\x89PNG\r\n\x1a\n" and image.stat().st_size <= 8000000
            result = dict(**info,**outcome,components=count,test=test,source_sha256=hashlib.sha256(body.encode()).hexdigest())
            (out/"verification.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf8")
            folder = it.newdir(root,"ToolRuns/Multisim")
            hashes = {}
            for name in outputs(result):
                raw = read(out/name)
                if name == "run.log":
                    raw = raw.replace(str(out).encode(),b"[temporary]")
                with (folder/name).open("xb") as dst:
                    dst.write(raw)
                hashes[name] = hashlib.sha256(raw).hexdigest()
            notify("Multisim · "+outcome["summary"]+(" · 超限" if outcome["exit"] else " · 达标"))
            return dict(**result,folder=folder.relative_to(Path(root).resolve()).as_posix(),hashes=hashes)


def read(path):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 16000000,
            "仿真文件缺失、过大或被替换 · "+path.name)
    with path.open("rb") as f:
        data = f.read(16000001)
    require(0 < len(data) <= 16000000, "仿真文件大小异常")
    return data


def outputs(unit):
    return FILES + (("schematic.png",) if unit.get("preview") else ())


def check_archive(z, base, meta):
    """Compare the package with its declared contents without trusting an imported verdict."""
    entry = meta.get("evidence",{}).get("multi",{})
    settings = meta["required_checks"]["multi"]
    results = entry.get("results",[])
    if not isinstance(settings,dict) or not 1 <= len(settings) <= 4 or len(results) != len(settings):
        return False
    if {item["path"] for item in results} != set(settings):
        return False
    for i,item in enumerate(results,1):
        if item.get("test") != settings[item["path"]] or item.get("exit") != 0:
            return False
        for name in outputs(item):
            try:
                info = z.getinfo(base+f"Multisim/{i:02d}/{name}")
            except KeyError:
                return False
            if not 0 < info.file_size <= 16000000 or hashlib.sha256(z.read(info)).hexdigest() != item["hashes"].get(name):
                return False
    return True


def verify(p, tools, token, notify, proof, owner=None):
    import quality, verification
    settings = p.get("required_checks",{}).get("multi")
    if not settings:
        return
    files = quality.files_of(p)
    entry = dict(setting=settings,count=0,passed=False,results=[])
    proof.setdefault("evidence",{})["multi"] = entry
    for path,test in settings.items():
        if owner and path not in owner["paths"]:
            continue
        try:
            if path not in files:
                raise CircuitError("尚未提交电路网表")
            notify("Multisim · 核对 "+path)
            unit = run(files[path],test,tools.get("multi"),p["workspace"],token,notify)
            entry["results"].append(dict(path=path,**unit))
            if test.get("requirement"):
                proof.setdefault("measurements",[]).append(dict(requirement=test["requirement"],path=path,
                    actual=unit["summary"],passed=unit["exit"]==0,tool="Multisim",folder=unit["folder"],
                    trace=unit["trace"],hashes=unit["hashes"]))
            entry["count"] += 1
            if unit["exit"]:
                raise CircuitError("仿真未达标 · "+unit["summary"])
            proof["checks"].append("Multisim 已验证 "+path+" · "+unit["summary"]+f" · {unit['pins']} 个引脚")
        except CircuitError as exc:
            proof["issues"].append(verification.issue(p,path,str(exc),"按原测量条件修复网表和器件参数，保留输入激励、节点及验收范围。"))
        except (ValueError,OSError,subprocess.SubprocessError,csv.Error) as exc:
            require(not token.is_set(),"已停止")
            entry["error"] = runner.short_error(str(exc))
            proof.setdefault("blocked","Multisim 未完成 · "+entry["error"])
            return
    entry["passed"] = entry["count"] == len(settings) and all(r["exit"] == 0 for r in entry["results"])


def artifacts(p):
    import quality
    proof = p.get("validation",{})
    entry = proof.get("evidence",{}).get("multi",{})
    if not entry.get("passed"):
        return {}
    require(proof.get("revision") == quality.fingerprint(p), "工程已变化，请重新运行 Multisim")
    root = it.workspace(p["workspace"])
    settings = p["required_checks"]["multi"]
    files = quality.files_of(p)
    require(entry["setting"] == settings and len(entry["results"]) == len(settings)
            and {r["path"] for r in entry["results"]} == set(settings), "仿真验收条件已变化")
    artifacts = {}
    for i,item in enumerate(entry["results"],1):
        path = item["path"]
        require(item["exit"] == 0 and item["test"] == settings[path] and
                item["source_sha256"] == hashlib.sha256(files[path].encode()).hexdigest(), "电路或验收参数已变化")
        folder = item["folder"]
        require(re.fullmatch(r"ToolRuns/Multisim/[0-9]{8}-[0-9]{6}-[0-9a-f]{6}",folder), "仿真目录异常")
        for name in outputs(item):
            target = root/folder/name
            require(it.inside(root,target) == target, "仿真文件路径已变化")
            data = read(target)
            require(hashlib.sha256(data).hexdigest() == item["hashes"].get(name), "仿真文件已变化，请重新仿真 · "+name)
            artifacts[f"Multisim/{i:02d}/{name}"] = data
    return artifacts
