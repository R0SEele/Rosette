"""Local Codex CLI adapter. No browser-supplied command, path, or shell."""
import json, os, queue, re, shutil, subprocess, tempfile, threading, time, tomllib
from pathlib import Path
from team import prompt, require

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def cli():
    if os.name=="nt":
        npm=shutil.which("codex.cmd")
        if npm:
            arch="arm64" if os.environ.get("PROCESSOR_ARCHITECTURE")=="ARM64" else "x64"
            triple="aarch64" if arch=="arm64" else "x86_64"
            cand=Path(npm).parent/"node_modules"/"@openai"/"codex"/"node_modules"/"@openai"/f"codex-win32-{arch}"/"vendor"/f"{triple}-pc-windows-msvc"/"bin"/"codex.exe"
            if cand.is_file(): return str(cand)
        return shutil.which("codex.exe")
    return shutil.which("codex")

def version():
    try:
        return subprocess.check_output([cli(),"--version"],stderr=subprocess.DEVNULL,timeout=8,creationflags=HIDDEN).decode().strip()[:80]
    except Exception:
        return ""

def flags():
    home=Path(os.environ.get("CODEX_HOME",Path.home()/".codex"))
    path=home/"config.toml"
    config=tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    args=["-a","never","--disable","shell_tool","--disable","apps","--disable","plugins","--disable","multi_agent","--disable","multi_agent_v2","-c",'model_reasoning_effort="medium"']
    for key in config.get("mcp_servers",{}):
        require(re.fullmatch(r"[\w-]+",key), "发现不兼容的外部工具名称，停止执行")
        args.extend(["-c",f"mcp_servers.{key}.enabled=false"])
    return args

def short_error(s):
    s=re.sub(r"https?://\S+|[\w.\-]{24,}|(?i:bearer)\s+\S+","[隐藏]",s)
    s=re.sub(r"\x1b\[[0-9;]*m","",s)
    return s.strip()[:280]

def stop_process(proc):
    if proc.poll() is None:
        if os.name=="nt":
            try: subprocess.run(["taskkill.exe","/PID",str(proc.pid),"/T","/F"],timeout=6,creationflags=HIDDEN,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except (OSError,subprocess.TimeoutExpired): pass
        if proc.poll() is None: proc.kill()
    proc.wait(timeout=10)

def execute(p, n, notify, cancel):
    body, schema=prompt(p,n)
    exe=cli()
    require(exe,"未找到本机 Codex CLI，请先安装并配置")
    with tempfile.TemporaryDirectory(prefix="Rosette-") as d:
        folder=Path(d)
        (folder/"schema.json").write_text(json.dumps(schema),encoding="utf-8")
        command=[exe,*flags(),"exec","--ephemeral","--skip-git-repo-check","--json","-s","read-only","--output-schema",str(folder/"schema.json"),"-o",str(folder/"result.txt"),"-"]
        env={k:v for k,v in os.environ.items() if k not in ("CODEX_THREAD_ID","CODEX_SESSION_ID","CODEX_CI","CODEX_PERMISSION_PROFILE","CODEX_INTERNAL_ORIGINATOR_OVERRIDE","CODEX_TOOL_CALL_ID","CODEX_MCP_PARENT_PID","CODEX_MCP_PARENT_BINDING","CODEX_APP_TOOLS_PIPE_PATH")}
        proc=subprocess.Popen(command,cwd=d,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,creationflags=HIDDEN)
        events=queue.Queue()
        def pipe():
            try:
                for line in proc.stdout: events.put(line.decode("utf-8","replace").strip())
            finally: events.put(None)
        def feed():
            try:
                with proc.stdin: proc.stdin.write(body.encode("utf-8"))
            except (OSError,ValueError): pass
        threading.Thread(target=pipe,daemon=True).start()
        threading.Thread(target=feed,daemon=True).start()
        error=tail=""
        started=time.monotonic()
        try:
            while True:
                require(not cancel.is_set(),"已停止")
                require(time.monotonic()-started<1200,"本次执行超过 20 分钟，已停止，可重试")
                try: line=events.get(timeout=.3)
                except queue.Empty: continue
                if line is None: break
                try: e=json.loads(line)
                except ValueError:
                    if "error" in line.lower(): tail=short_error(line)
                    continue
                if not isinstance(e,dict): continue
                kind=e.get("type")
                if kind=="turn.started": notify("已接收任务，正在处理")
                if kind=="turn.completed":
                    usage=e.get("usage",{})
                    notify(f"已返回结果，正在校验 · 输出 {usage.get('output_tokens',0)} tokens")
                if kind in ("error","turn.failed"):
                    error=short_error(str(e.get("message") or (e.get("error") or {}).get("message","")))
                if kind=="item.started" and e.get("item",{}).get("type") in ("command_execution","mcp_tool_call","collab_tool_call"):
                    raise ValueError("检测到当前任务范围外的工具请求，已停止")
            proc.wait(timeout=10)
        finally:
            stop_process(proc)
            proc.stdout.close()
        result=folder/"result.txt"
        require(proc.returncode==0 and result.is_file(),error or tail or "Codex 未返回结果。请检查本机模型配置、额度与网络。")
        raw=result.read_text(encoding="utf-8-sig").strip()
        raw=re.sub(r"^"+chr(96)*3+r"(?:json)?\s*|\s*"+chr(96)*3+"$","",raw)
        try: return json.loads(raw)
        except ValueError: raise ValueError("Codex 未返回有效的结构化结果，请重试") from None
