"""Read-only discovery is distinct from a successful trial or a licensed build."""
from functools import lru_cache
from pathlib import Path
import os
import shutil
import tempfile
import sys
import hashlib
import re

import delivery

def _parts(key,value):
    if isinstance(value,dict):value=value.get("path")
    if not value:return []
    items=list(value) if isinstance(value,(tuple,list)) else [value]
    if key=="keil" and len(items)!=2:return []
    if key in ("gowin","viv") and len(items)==1 and Path(items[0]).is_absolute():
        names=("gw_sh.exe",) if key=="gowin" else ("xvlog.bat","xelab.bat","xsim.bat")
        return [str(Path(items[0])/s) for s in names]
    return items

@lru_cache(maxsize=128)
def _version(filename,size,mtime):
    info=""
    if os.name=="nt":
        import ctypes as ct
        try:
            name=ct.c_wchar_p(filename)
            lib=ct.windll.version
            amount=lib.GetFileVersionInfoSizeW(name,None)
            if 0<amount<1048576:
                data=ct.create_string_buffer(amount)
                if lib.GetFileVersionInfoW(name,0,amount,data):
                    ptr=ct.POINTER(ct.c_uint32)()
                    length=ct.c_uint()
                    if lib.VerQueryValueW(data,ct.c_wchar_p("\\"),ct.byref(ptr),ct.byref(length)) and length.value>=16:
                        info=".".join(map(str,[ptr[2]>>16,ptr[2]&65535,ptr[3]>>16,ptr[3]&65535]))
        except (OSError,AttributeError,ValueError):pass
    # File identity is also retained for scripts without vendor version resources.
    return dict(name=Path(filename).name,version=info,size=size,mtime=mtime)

def component(name):
    if name=="internal":return dict(name="Rosette",version=sys.version.split()[0])
    if not isinstance(name,str) or not name:return None
    path=Path(name)
    if not path.is_absolute():return dict(name=path.name,version="") if len(path.parts)==1 else None
    try:
        if not path.is_file():return None
        stat=path.stat()
        return _version(str(path),stat.st_size,stat.st_mtime_ns)
    except OSError:return None

def chain(endpoints):
    return {k:[component(x) or dict(name="组件缺失",version="") for x in _parts(k,v)] for k,v in endpoints.items()}

def preflight(project,endpoints=None,*,probe=False,samples=None):
    import probes, tool_profiles
    endpoints=endpoints or {}
    samples=samples or {}
    required=set(project.get("required_checks",{}))
    targets=delivery.scopes(project)
    if project.get("run_tools") and any(s["target"]=="flash" for s in targets):required.add("gowin")
    recommended=set()
    for s in targets:
        t=s["target"]
        recommended.update({"flash":["gowin"],"cad":["sw","fc"],"simulation":["multi"],
                            "pcb":["kicad"],"firmware":["keil","mx","arm"] if s["family"]=="stm32" else [],
                            "fpga":["viv","vivimpl"] if s["family"] in ("amd7","ultrascale","zynq") else []}.get(t,[]))
    rows=[]
    for key in sorted(required|recommended):
        parts=_parts(key,endpoints.get(key))
        found=[component(item) for item in parts]
        available=bool(found and all(found))
        helper=tool_profiles.RECIPES.get(key,{}).get("helper") or {"viv":"xvlog / xelab / xsim","gowin":"gw_sh.exe","node":"node.exe","arm":"armclang.exe","multi":"Multisim COM"}.get(key,key)
        if key=="keil":helper="UV4.exe、CubeMX 及 MCU 器件库"
        label=probes.LABELS.get(key,"GOWIN FPGA Designer" if key=="gowin" else key)
        summary="、".join(" ".join((x["name"],x["version"] or "版本未提供")) for x in found if x)
        internal=endpoints.get(key)=="internal"
        verified=bool(project.get("validation",{}).get("evidence",{}).get(key,{}).get("passed") and
                      project.get("toolchain",{}).get(key)==found and available)
        status="verified" if verified else "found" if available else "missing"
        detail=("本轮运行通过 · " if verified else "已发现 · " if available else "未找到 "+helper)+summary
        if available and not internal and not verified:detail+=" · 许可和器件支持待试跑"
        if available and key in samples and not verified:detail+=" · 有样例记录，可重新试跑"
        rows.append(dict(key=key,label=label,status=status,required=key in required,detail=detail,
                         fix="" if available else "在软件支持页定位 "+helper+"，或保留源码等待原厂验证"))
    workspace=project.get("workspace","")
    if workspace:
        ok=False
        details="工作区不存在或无法读取"
        try:
            folder=Path(workspace)
            if folder.is_dir():
                free=shutil.disk_usage(folder).free
                ok=free>=64*1024**2 and os.access(folder,os.W_OK)
                if probe and ok:
                    with tempfile.TemporaryFile(dir=folder,prefix=".rosette-probe-") as stream:
                        stream.write(b"rosette")
                        stream.flush()
                details=f"剩余 {free/1024**3:.1f} GB · "+("写入试验通过" if ok and probe else "待试写" if ok else "空间不足或目录只读")
        except OSError:ok=False
        rows.append(dict(key="workspace",label="产品工作区",status="verified" if ok and probe else "found" if ok else "missing",
                         required=True,detail=details,fix="" if ok else "重新选择可写目录，并保留至少 64 MB 空间"))
    missing=[r for r in rows if r["required"] and r["status"]=="missing"]
    return dict(ready=not missing,checks=rows,missing=[x["key"] for x in missing],
                summary="必需组件已找到，运行结果另行核对" if not missing and rows else "未指定本机工具" if not rows else "缺少 "+"、".join(x["label"] for x in missing))
