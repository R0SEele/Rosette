"""Independent test fixtures and clean-directory reproduction of approved inputs."""
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

import delivery
import quality
import runner
from team import require, safe_path

def verify_benches(project,files,proof):
    """A log containing PASS alone is insufficient. Freeze executable assertions across repairs."""
    baseline=dict(project.get("test_baseline",{}))
    for path,body in files.items():
        if not path.lower().endswith((".v",".sv")):continue
        clean=re.sub(r"/\*.*?\*/|//[^\n]*","",body,flags=re.S)
        if not re.search(r"\bmodule\s+tb_\w+",clean):continue
        # Require a data-dependent assertion connected to an explicit failure path.
        checks=re.findall(r"\b(?:if|assert)\s*\(([^;\n]{1,450})\)\s*(?:else\s*)?(?:begin\s*)?(?:\$fatal|\$error|\$display\s*\(\s*\"FAIL)",clean,re.I)
        checks=[re.sub(r"\s+","",s) for s in checks if re.search(r"[A-Za-z_]",s) and not re.fullmatch(r"[\d'bhdx_]+",s,re.I)]
        if not checks:
            proof["issues"].append(dict(task=owner(project,path),category="test",reason=path+" · 仅输出 PASS 或缺少可判失败的断言",
                                        fix="用真实输入驱动被测模块，逐项比较输出与预期，错误分支明确输出 FAIL 或调用 $fatal。"))
        elif path not in baseline:baseline[path]=checks
        elif not set(baseline[path])<=set(checks):
            proof["issues"].append(dict(task=owner(project,path),category="test",reason=path+" · 原有断言被删除或改写",
                                        fix="恢复最初测试断言并修正实现。如原本预期确有误，需单独更改验收计划。"))
    for path in baseline:
        if path not in files or not re.search(r"\bmodule\s+tb_\w+",files[path]):
            proof["issues"].append(dict(task=owner(project,path),category="test",reason=path+" · 缺失基线测试",
                                        fix="恢复测试与失败断言，保留原有验收条件。"))
    proof["test_baseline"]=baseline

def owner(p,path):
    import repair
    return repair.owner(p,path)

def restore(payload,files,folder):
    """Only materialize the explicit, validated text input set in an empty directory."""
    require(not any(folder.iterdir()),"复现目录必须为空")
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        require(len(z.namelist())==len(set(name.casefold() for name in z.namelist())),"复现包内存在重复路径")
        for name,body in files.items():
            key="deliverables/"+safe_path(name)
            require(key in z.namelist() and z.getinfo(key).file_size==len(body.encode()),"复现包缺少或改变了 "+name)
            raw=z.read(key)
            require(raw==body.encode(),"复现包内容不一致 · "+name)
            path=folder/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as stream:stream.write(raw)

def environment(root):
    env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","SYSTEMDRIVE","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE","DOTNET_ROOT"}}
    env.update(HOME=str(root),USERPROFILE=str(root),TMP=str(root),TEMP=str(root),TMPDIR=str(root),
               DOTNET_CLI_HOME=str(root),DOTNET_CLI_TELEMETRY_OPTOUT="1",DOTNET_NOLOGO="1",DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1")
    return env

def execute(command,cwd,token,stdin="",timeout=12):
    """Run only after explicit approval. A temporary directory is not an OS sandbox."""
    require(not token.is_set(),"已停止")
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="Rosette-io-",ignore_cleanup_errors=True) as temp:
        root=Path(temp)
        (root/"input").write_bytes(stdin.encode())
        with (root/"input").open("rb") as data,(root/"output").open("wb") as out,(root/"error").open("wb") as err:
            process=subprocess.Popen(command,cwd=cwd,env=environment(root),stdin=data,stdout=out,stderr=err,
                                     creationflags=runner.HIDDEN)
            try:
                while process.poll() is None:
                    require(not token.wait(.05),"已停止")
                    require(time.monotonic()-started<timeout,"测试进程超时")
                    require((root/"output").stat().st_size+(root/"error").stat().st_size<2000000,"测试输出过大")
            finally:runner.stop_process(process)
        def read(name):
            with (root/name).open("rb") as stream:
                return stream.read(25000).decode("utf-8","replace").replace("\r\n","\n")
        return process.returncode,read("output"),read("error")

def command_for(entry,root,token):
    suffix=Path(entry).suffix.lower()
    if suffix==".py":
        boot="import runpy,sys;sys.path[:0]=[sys.argv[1],sys.argv[2]];sys.argv=sys.argv[3:];runpy.run_path(sys.argv[0],run_name='__main__')"
        return [sys.executable,"-I","-S","-B","-X","utf8","-c",boot,str(root),str((root/entry).parent),entry]
    if suffix in (".js",".cjs",".mjs"):
        node=shutil.which("node")
        require(node,"没有可用的 Node 运行时")
        return [node,entry]
    if suffix in (".c",".cpp"):
        exe=next((shutil.which(x) for x in (("clang","gcc") if suffix==".c" else ("clang++","g++")) if shutil.which(x)),None)
        require(exe,"运行本用例需要本机 C/C++ 编译器（GCC 或 Clang）")
        target=root/("app.exe" if os.name=="nt" else "app")
        code,out,err=execute([exe,entry,"-o",str(target)],root,token,timeout=60)
        if code:raise BuildError(runner.short_error(err or out))
        return [str(target)]
    if suffix==".cs":
        dotnet=shutil.which("dotnet")
        require(dotnet,"缺少 .NET SDK")
        code,out,err=execute([dotnet,"--list-sdks"],root,token)
        versions=[int(v) for v in re.findall(r"(?m)^(\d+)\.",out) if 8<=int(v)<=10]
        require(versions,"未安装受支持的 .NET 8 至 10 SDK")
        # Generate an isolated project. User-provided MSBuild targets are not loaded.
        with tempfile.TemporaryDirectory(prefix="Rosette-csharp-",ignore_cleanup_errors=True) as d:
            isolated=Path(d)
            shutil.copyfile(root/entry,isolated/"Program.cs")
            (isolated/"App.csproj").write_text(f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net{max(versions)}.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings><NuGetAudit>false</NuGetAudit></PropertyGroup></Project>')
            (isolated/"NuGet.Config").write_text('<configuration><packageSources><clear /></packageSources></configuration>')
            code,out,err=execute([dotnet,"build","App.csproj","-o","out","--disable-build-servers","--nologo"],isolated,token,timeout=120)
            if code:raise BuildError(runner.short_error(err or out))
            shutil.copytree(isolated/"out",root/"Rosette-output")
        return [dotnet,str(root/"Rosette-output"/"App.dll")]
    raise ValueError("不支持的运行入口")

class BuildError(ValueError):pass

def compare(p,files,token,notify,proof,payload=None):
    if not p.get("cases"):return
    if not allowed(p,"runtime"):
        proof.setdefault("blocked","需确认在本机运行工程副本。请核对入口和测试预期后授权。")
        return
    if payload is None:
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w",zipfile.ZIP_DEFLATED) as z:
            for k,v in files.items():z.writestr("deliverables/"+k,v.encode())
        payload=data.getvalue()
    tests=proof["runtime"]=[]
    failed=set()
    for i,case in enumerate(p["cases"],1):
        entry=case["entry"]
        if entry in failed:continue
        notify(f"独立运行 {i}/{len(p['cases'])} · "+entry)
        started=time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix="Rosette 独立复现 ",ignore_cleanup_errors=True) as folder:
                root=Path(folder)
                restore(payload,files,root)
                cmd=command_for(entry,root,token)
                code,out,err=execute(cmd,root,token,case["stdin"])
                out=out.removesuffix("\n")
                passed=code==case["exit"] and out==case["expected"].replace("\r\n","\n").removesuffix("\n")
                tests.append(dict(case=case,requirement=case["requirement"],code=code,stdout=out[:8000],
                                  stderr=runner.short_error(err.replace(str(root),"工程")),passed=passed,
                                  elapsed_ms=round((time.monotonic()-started)*1000)))
                if not passed:
                    raise BuildError(f"用例 {i} · 应退出 {case['exit']} 输出 {case['expected'][:140]!r}，实际退出 {code} 输出 {out[:140]!r} · {tests[-1]['stderr']}")
        except BuildError as err:
            proof["issues"].append(dict(task=owner(p,entry),category="implementation",reason=entry+" · "+str(err),
                                        fix="用锁定输入复现并修复实现，保留全部测试预期，包括异常分支。"))
        except (ValueError,OSError,subprocess.SubprocessError,zipfile.BadZipFile) as err:
            require(not token.is_set(),"已停止")
            if "超时" in str(err) or "输出过大" in str(err):
                proof["issues"].append(dict(task=owner(p,entry),category="implementation",reason=entry+" · "+str(err),fix="修正循环、输入结束处理或输出量。"))
            else:proof.setdefault("blocked","运行环境未就绪 · "+runner.short_error(str(err)))
            failed.add(entry)
    proof["checks"].append(f"独立运行 · {sum(t['passed'] for t in tests)}/{len(p['cases'])} 项通过")
    proof["reproduction"]=dict(files=len(files),tests=len(tests),passed=len(tests)==len(p["cases"]) and all(t["passed"] for t in tests))

def allowed(p,operation,identity=""):
    item=p.get("permissions",{}).get(operation,{})
    return bool(item.get("expires",0)>int(time.time()) and item.get("project")==p.get("id") and item.get("identity","")==identity)

def grant(p,operation,identity="",minutes=60):
    require(operation in ("runtime","network","deploy","flash","motion","original","instrument","remote_read","worker","build"),"未知权限")
    require(isinstance(identity,str) and len(identity)<=500 and type(minutes) is int and 1<=minutes<=480,"授权范围或时长无效")
    if operation in ("deploy","flash","motion","instrument","remote_read","worker","original"):
        require(identity.strip(),"须绑定具体设备、人员或文件版本")
    p.setdefault("permissions",{})[operation]=dict(project=p["id"],identity=identity,expires=int(time.time())+minutes*60)
    audit(p,operation,"已授权",identity)

def audit(p,operation,action,identity=""):
    entries=p.setdefault("access_log",[])
    entries.append(dict(time=int(time.time()),action=action,operation=operation,revision=p.get("rev",0),
                        identity=delivery.sha(identity.encode())[:12] if identity else ""))
    del entries[:-250]

def verify_bundle(p,raw):
    """Reopen the exact archive. Never automatically execute anything read from an external file."""
    files=quality.files_of(p)
    with tempfile.TemporaryDirectory(prefix="墨玫 解压校验 ") as folder:
        restore(raw,files,Path(folder))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(z.testzip() is None,"交付包校验失败")
            meta=json.loads(z.read(".rosette-report.json"))
            require(meta["revision"]==quality.fingerprint(p),"导出时工程已变化")
            for name,digest in meta["inputs"].items():require(delivery.sha(z.read("deliverables/"+name))==digest,"源码摘要不符")
            for name,digest in meta.get("outputs",{}).items():require(delivery.sha(z.read(name))==digest,"产物摘要不符")
            for doc in meta["documents"]:require(z.getinfo(doc["path"]).file_size>0,"文档缺失 · "+doc["path"])
    return True
