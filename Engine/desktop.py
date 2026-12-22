"""Desktop service, private UTF-8 stdio only. One instance owned by Rosette.exe."""
import base64,json,os,uuid,sys,re,threading,subprocess,traceback,time
from urllib.parse import urlsplit,parse_qs
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from engine import Engine,log
from team import ROLES,WORKERS,text,require
import runner,devices,integrations as it,skillhub,copy
import domains, design, quality, verification, repair

def snapshot(tools,platform,secondary=None,modules=None):
    def match(t):
        if modules:return any(domains.fits(t,m["family"]) for m in modules)
        return any(it.usable(t,k) for k in [platform,*(secondary or [])])
    return {r:[dict(name=t["name"],ext=t["ext"],scope=t["note"] or "用户可手动打开软件和文件") for t in tools.values() if t["path"] and r in t["roles"] and match(t)] for r in WORKERS}

class Desktop:
    def __init__(self,base=it.ROOT.parent/"data",*,managed=False,demo=False):
        from storage import Store
        self.store=Store(base) if managed else None
        self.engine=Engine(base,store=self.store,managed=managed)
        self.demo=demo
        if demo:
            from fixture import simulate, simulate_worker
            self.engine.execute=simulate
            self.engine.worker=simulate_worker
        self.file=Path(base)/"desktop.json"
        self.config=json.loads(self.file.read_text(encoding="utf-8")) if self.file.is_file() else dict(custom={},devices={},root="",platform="other",board="")
        self.mutex=threading.RLock()
        self.hardware=threading.Lock()
        self.monitor=devices.Monitor()
        self.cli=runner.version()
        self.scan_issues=[]
        self.tools=it.discover(self.config["custom"],self.config.get("scan_roots",[]),self.scan_issues)
        if demo:self.cli="离线验证"
        else:self.engine.tool_provider=lambda:verification.local_tools(self.tools)
        self.pending=0
        self.package=None
        self.consults={}

    def consult(self,op,d):
        key=d["id"]
        with self.engine.lock:
            external=bool(self.package and self.package["id"]==key)
            source=self.package if external else self.engine.jobs.get(key)
            require(source,"项目或交付包已关闭")
            history=source.get("_messages",[]) if external or not self.store else self.store.conversation(key)
            if op=="conversation":return dict(messages=history)
            if op=="cancel_consult":
                if token:=self.consults.get(key):token.set()
                return {}
            require(not self.consults,"正在回答问题，请等待答复或先停止")
            require(external or d.get("rev")==source["rev"],"工程已变化，请刷新后再问")
            question=text(d["question"],2000)
            role=d["role"]
            ctx=copy.deepcopy(source)
            if external:ctx.update(codex_model=self.config.get("codex_model",""),effort=self.config.get("effort",""))
            unit=dict(id="consult",role=role,question=question,history=history)
            require(role in {"lead","review",*(n["role"] for n in ctx["nodes"])},"请选择项目内岗位")
            token=self.consults[key]=threading.Event()
        def report(event):
            if external or not isinstance(event,runner.TurnUsage):return
            # A read-only question must not invalidate the revision being discussed.
            with self.engine.lock:
                current=self.engine.jobs.get(key)
                if current is not None:
                    event.add_to(current)
                    self.engine.save(current)
        try:
            result=self.engine.execute(ctx,unit,report,token)
            entry=dict(role=role,question=question,answer=text(result["answer"],12000),rev=ctx.get("rev",0),time=int(time.time()*1000))
            with self.engine.lock:
                require(not token.is_set() and (self.package is source if external else key in self.engine.jobs),"答疑已停止或项目已关闭")
                messages=(history+[entry])[-50:]
                if external or not self.store:source["_messages"]=messages
                else:self.store.save_conversation(key,messages)
                return dict(messages=messages,token_usage=None if external else self.engine.jobs[key].get("token_usage",{}).copy())
        finally:
            with self.engine.lock:self.consults.pop(key,None)


    def save(self):
        temp=self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.config,ensure_ascii=False,indent=2),encoding="utf-8")
        temp.replace(self.file)

    def templates(self):
        return {**design.BUILTINS,**self.config.get("templates",{})}

    def info(self):
        with self.mutex:
            return dict(app="Rosette",roles=ROLES,workers=WORKERS,cli=self.cli,tools=self.tools,checks=verification.local_tools(self.tools),platforms=it.groups,scan_roots=self.config.get("scan_roots",[]),scan_issues=self.scan_issues,
                        codex_model=self.config.get("codex_model",""),effort=self.config.get("effort",""),
                        document_types=design.DOCUMENTS,document_presets=design.PRESETS,
                        routes=design.ROUTES,templates=self.templates(),fields=design.FIELDS,types=domains.TYPES,type_order=list(domains.TYPES),root=self.config["root"],platform=self.config["platform"],
                        board=self.config["board"],modules=domains.modules_for(self.config),rules=self.config.get("rules",{}))

    def request(self,action,d):
        parsed=urlsplit(action)
        op=parsed.path
        qs={k:v[0] for k,v in parse_qs(parsed.query).items()}
        if op=="state":
            state=self.engine.view(qs.get("id"),qs.get("rev"))
            if state["project"]:
                with self.engine.lock:
                    state["project"]["matched_rules"]=design.lesson_sources(self.engine.jobs.values(),state["project"],"lead")
                state["project"]["quality"]=state.pop("quality")
                state["project"]["stage"]=repair.stage(state["project"])
            return state
        if op=="info":return self.info()
        if op=="inspect_zip":
            import zipfile
            try:p=quality.archive(d["native"])
            except (OSError,zipfile.BadZipFile,KeyError,TypeError,AttributeError,UnicodeError,IndexError,RecursionError) as err:
                raise ValueError("无法读取 Rosette 交付清单，请检查 ZIP 结构与内容") from err
            p.update(id="zip-"+uuid.uuid4().hex,rev=0)
            with self.engine.lock:self.package=p
            return dict(id=p["id"],title=p["title"],quality=p["quality"],nodes=p["nodes"],
                files=[k for k,v in p["_files"].items() if isinstance(v,str)])
        if op=="adopt":
            with self.engine.lock:
                require(self.package and self.package["id"]==d["id"],"请重新选择交付包")
                source=copy.deepcopy(self.package)
            data=dict(title=source["title"][:45]+" · 修复",goal=source["goal"],workspace=str(it.workspace(d["workspace"])),
                      platform=source.get("platform") or "other",secondary=source.get("secondary",[]),
                      target=quality.target(source),codex_model=self.config.get("codex_model",""),effort=self.config.get("effort",""))
            modules=domains.normalize(data)
            data["materials"]="\n".join(str(q.get("question",""))+" "+str(q.get("answer","")) for q in source["decisions"] if isinstance(q,dict))[:15000]
            data["documents"]=design.freeze({k:k for k in design.PRESETS["基础交接"]},self.templates(),None)
            data.update(tools=snapshot(self.tools,data["platform"],data["secondary"],modules),tool_status=design.tool_status(modules,self.tools))
            return dict(id=self.engine.adopt(source,data))
        if op=="zip_file":
            with self.engine.lock:
                require(self.package and self.package["id"]==d["id"],"请重新打开交付包")
                body=self.package["_files"].get(d["name"])
                require(isinstance(body,str),"此文件不支持预览")
                return dict(body=body)
        if op in ("conversation","consult","cancel_consult"):return self.consult(op,d)
        if op=="models":
            if self.demo:
                ids=["demo-standard","demo-pro","demo-mini"]
                return dict(models=ids,capabilities={k:dict(efforts=["low","medium"]+([] if k=="demo-mini" else ["high","xhigh"]),
                            default="medium",images=k!="demo-mini",primary=k==ids[0]) for k in ids})
            try:return runner.list_models(details=True)
            except (OSError,ValueError,subprocess.SubprocessError):
                return dict(models=[],error="未能读取模型列表。请检查本机 Codex 版本和登录状态，可继续使用默认设置或手填 ID。")
        if op=="default_model":
            with self.mutex:
                before=self.config
                self.config=dict(before,codex_model=runner.model_id(d["codex_model"]),effort=runner.effort_id(d.get("effort","")))
                try:self.save()
                except OSError:
                    self.config=before
                    raise
                return self.info()
        if op=="template":
            with self.mutex:
                library=self.config.setdefault("templates",{})
                key=d.get("key")
                if key:require(key in library,"内置模板请另存为副本")
                if d.get("remove"):
                    require(key,"请选择自定义模板")
                    del library[key]
                else:
                    item=design.template(d["name"],d["body"])
                    require(not any(k!=key and v["name"]==item["name"] for k,v in self.templates().items()),"模板名称重复")
                    require(key or len(library)<80,"最多保存 80 份自定义模板")
                    library[key or "user-"+uuid.uuid4().hex]=item
                self.save()
                return self.info()
        if op=="template_read":return dict(body=design.read_template(d["native"]))
        if op=="rescan_cli":
            self.cli=runner.version()
            return self.info()
        if op=="documents":
            with self.mutex:library=self.templates()
            return self.engine.set_documents(d["id"],d["rev"],d["documents"],library,d.get("publish") is True)
        if op in ("preview_report","preview_document"):
            with self.engine.lock:
                p=self.engine.jobs[d["id"]]
                require(p["status"] in ("ready","done","changes"),"请等待审查结束")
                kind="delivery" if op=="preview_report" else d["kind"]
                layout=design.selected(p).get(kind)
                require(layout,"未选择这份文档")
                return dict(body=design.render(p,kind,layout,design.fields_for(p)))
        if op=="answer_image":
            with self.engine.lock:
                require(self.store and d["id"] in self.engine.jobs and type(d["seq"]) is int,"找不到图片")
                return dict(png=base64.b64encode(self.store.picture(d["id"],d["seq"])).decode("ascii"))
        if op=="queue":return self.engine.queue()
        if op=="dispatch":return self.engine.dispatch(d["id"],d["task"])
        if op=="rules":
            with self.mutex:
                self.config["rules"]={k:text(v,1600) for k,v in d.items() if k in ROLES}
                self.save()
            return {}
        if op=="skills":
            with self.engine.lock:project=copy.deepcopy(self.engine.jobs.get(d.get("id")))
            return skillhub.inspect_project(project)
        if op=="empty_trash":
            require(d.get("confirmed") is True,"请先确认清空回收站")
            return dict(count=self.engine.purge(d.get("items"),True))
        if op=="skill_setup":
            return self.engine.prepare_skills(d["id"],d["rev"],d.get("choices"),d["auto"],d.get("install",True))
        if op=="action":
            if d["op"] in ("approve","resume","revise","repair"):
                with self.engine.lock:
                    p=self.engine.jobs[d["id"]]
                    expected={"approve":("approval",),"resume":("paused","failed"),"revise":("ready","changes"),"repair":("ready","changes")}
                    require(p["status"] in expected[d["op"]] and d["rev"]==p["rev"],"项目已更新，请重新核对")
                    needed=d["op"]!="resume" or any(n["paths"] and n["state"]!="done" for n in p["nodes"])
                if needed:
                    state=self.engine.prepare_skills(d["id"],d["rev"],None,None,False,True)
                    require(state["ok"],state["message"]+"\n可在「项目技能」中重试安装或取消勾选。")
                    d["rev"]=state["rev"]
            self.engine.action(d["id"],d["op"],d)
            return dict(ok=True)
        if op=="canClose":return dict(running=bool(self.engine.active or self.consults),hardware=self.hardware.locked() or bool(self.engine.maintaining))
        if op=="export":
            path=Path(d["native"])
            require(path.suffix.lower()==".zip","目标文件须为 ZIP")
            path.write_bytes(self.engine.bundle(d["id"]))
            return dict(ok=True)
        if op=="tools":
            with self.mutex:
                if "scan_roots" in d:
                    roots=d["scan_roots"]
                    require(isinstance(roots,list) and len(roots)<=8,"最多选择 8 个软件目录")
                    paths=[]
                    for entry in roots:
                        path=Path(text(entry,500))
                        require(it.local_path(path) and path!=path.parent and
                                (entry in self.config.get("scan_roots",[]) or path.is_dir()),"请选择本机软件文件夹，不能扫描整块硬盘")
                        if path not in paths:paths.append(path)
                    self.config["scan_roots"]=list(map(str,paths))
                if d.get("remove"): self.config["custom"].pop(d["remove"],None)
                if d.get("native"):
                    path=Path(d["native"]).resolve()
                    require(path.is_file() and path.suffix.lower()==".exe","请选择本机软件的 EXE 文件")
                    key=d.get("key") or "custom"+uuid.uuid4().hex[:10]
                    if key in it.catalog:
                        tool=dict(it.catalog[key])
                    else:
                        require(d["role"] in WORKERS and d["platform"] in ["",*it.groups],"选择负责人和平台")
                        tool=dict(name=text(d["name"],70),id=key,roles=[d["role"]],platforms=[d["platform"]] if d["platform"] else [],note="手动绑定。可启动程序或传入匹配的工程文件。",ext=re.findall(r"[a-z0-9_]+",d["ext"].lower())[:24])
                    tool["path"]=str(path)
                    self.config["custom"][key]=tool
                self.scan_issues=[]
                self.tools=it.discover(self.config["custom"],self.config.get("scan_roots",[]),self.scan_issues)
                self.save()
                with self.engine.lock:
                    for p in self.engine.jobs.values():
                        if p["status"] not in ("approval","clarifying","failed","paused","changes","ready") or p["id"] in self.engine.maintaining:continue
                        modules=domains.modules_for(p)
                        status=design.tool_status(modules,self.tools)
                        library=snapshot(self.tools,p.get("platform",""),p.get("secondary"),modules)
                        if status!=p.get("tool_status",[]) or library!=p.get("tools",{}):
                            p.update(tools=library,tool_status=status)
                            log(p,"","已更新可用软件，重新规划可调整工具路线")
                            self.engine.save(p)
                return self.info()
        if op=="create":
            require(self.cli,"请先配置本机 Codex CLI")
            with self.mutex:
                d.setdefault("codex_model",self.config.get("codex_model",""))
                d.setdefault("effort",self.config.get("effort",""))
            modules=domains.normalize(d)
            root=it.workspace(d["workspace"])
            if d["mode"]=="auto":d["roles"]=WORKERS
            extra=d.get("secondary",[])
            require(isinstance(extra,list) and all(x in it.groups for x in extra),"附加平台不正确")
            with self.mutex:library=self.templates()
            choices=d.get("documents",{"delivery":d["template"]} if "template" in d else {k:k for k in design.PRESETS["基础交接"]})
            with self.engine.lock:
                source=self.engine.jobs.get(d.get("source"))
                d["documents"]=design.freeze(choices,library,source)
            d["template"]=d["documents"].get("delivery",{})
            d["tool_status"]=design.tool_status(modules,self.tools)
            d["tools"]=snapshot(self.tools,d["platform"],extra,modules)
            d["workspace"]=str(root)
            refs=d.get("references",[])
            require(len(refs)<=6 and all(r["role"] in ["all",*WORKERS] and len(r["body"])<=20000 for r in refs) and sum(len(r["body"]) for r in refs)<=42000,"资料最多 6 份，合计最多 42000 字")
            d["references"]=[dict(role=r["role"],name=text(r["name"],260),body=text(r["body"],20000)) for r in refs]
            return dict(id=self.engine.create(d))
        if op=="workspace":
            root=str(it.workspace(d["root"]))
            modules=domains.normalize(d)
            board=text(d.get("board",""),120,True)
            if d.get("bind"):
                with self.engine.lock:
                    p=self.engine.jobs[d["bind"]]
                    require(p["status"] not in ("planning","working","stopping"),"请先停止当前任务")
                    require(p["id"] not in self.engine.maintaining,"技能正在安装")
                    if p.get("workspace")!=root:
                        if p.get("collaboration"):
                            import shared
                            updated=dict(p,workspace=root)
                            shared.snapshot(updated)
                            p.update(shared=updated["shared"],share_seq=updated["share_seq"])
                        p.pop("undo_remove",None)
                        p["skill_installed"]={}
                        p.pop("build",None)
                        p.pop("build_candidate",None)
                        p.pop("build_input",None)
                    p["workspace"]=root
                    p.pop("delivery",None)
                    log(p,"","已指定产品工作区。旧文件保留在原目录。")
                    self.engine.save(p)
            with self.mutex:
                self.config.update(root=root,platform=d["platform"],board=board,modules=modules,secondary=d["secondary"])
                self.save()
            return self.info()
        if op=="publish":
            with self.engine.lock:
                p=self.engine.jobs[d["id"]]
                require(p["status"] in ("ready","done","changes"),"请等待本轮审查结束")
                try:p["delivery"]=it.publish(p)
                except (OSError,ValueError) as ex:
                    design.record(p,"lead","另存交付",str(ex))
                    log(p,"","另存交付失败")
                    self.engine.save(p)
                    raise
                p.pop("undo_remove",None)
                log(p,"","已另存一份模块交付")
                self.engine.save(p)
                return dict(message=p["delivery"])
        if op=="devices":
            key=os.path.normcase(os.path.normpath(d["root"])) if d.get("root") else "_local"
            with self.mutex:
                registry=self.config["devices"]
                key=next((k for k in registry if os.path.normcase(os.path.normpath(k))==key),key)
                records=registry.setdefault(key,[])
                if d.get("add"):
                    require(len(records)<24,"本工作区最多登记 24 项")
                    if d["kind"]=="ssh":rec=devices.ssh_record(d)
                    else:
                        found=next((o for o in devices.inventory() if o["key"]==d["key"]),None)
                        require(found,"设备已离线，请重新选择")
                        rec=dict(kind="usb",key=found["key"],name=text(d["name"],60),label=found["label"])
                    if rec["kind"]=="usb":
                        require(not any(x.get("key")==rec["key"] for x in records),"此接口已绑定")
                        rec["platform"]=d.get("platform","other")
                        require(rec["platform"] in it.groups,"请选择开发板平台")
                    else:
                        require(not any(x.get("host")==rec["host"] and x["port"]==rec["port"] and x["user"]==rec["user"] for x in records),"此主控和账号已登记")
                    rec["id"]=uuid.uuid4().hex[:14]
                    records.append(rec)
                    self.save()
                if d.get("remove"):
                    records[:]=[r for r in records if r["id"]!=d["remove"]]
                    self.save()
                current=list(records)
            if d.get("connect"):
                r=next((x for x in current if x["id"]==d["connect"] and x["kind"]=="ssh"),None)
                require(r,"找不到当前工作区的设备")
                return dict(message=devices.ssh(r,True) if d["terminal"] else self.monitor.verify(r,d.get("health",False)))
            return self.monitor.status(current,force=d.get("force",False))
        root=it.workspace(d.get("root","")) if d.get("root") else None
        if op=="reveal":
            require(root,"请先设置产品工作区")
            target=it.inside(root,d["target"]) if d.get("target") else root
            require(target.is_dir(),"目录不存在")
            os.startfile(str(target),"explore")
            return {}
        if op=="inspect":
            require(root,"请先设置工作区")
            file=it.inside(root,d["native"])
            matching=[k for k,t in self.tools.items() if t["path"] and it.extension(file) in t["ext"] and k not in ("mat","viv","ren","cubeide","imager")]
            body=it.read_file(file)
            if file.suffix.lower() in (".md",".markdown") and d.get("reading"):
                require(file.stat().st_size<=2_000_000,"文档超过 2 MB，请在编辑器中查看")
                body=file.read_text(encoding="utf-8-sig",errors="replace")
            return dict(name=str(file.relative_to(root)),body=body,matches=matching)
        if op=="open":
            t=self.tools[d["key"]]
            require(t["path"] and Path(t["path"]).is_file(),"未检测到该软件，请先指定安装路径")
            require(t["id"]!="ssh","请在设备页选择主控")
            args=[t["path"]]
            if d.get("relative"):
                require(root,"请先设置工作区")
                d["native"]=str(it.inside(root,root/d["relative"]))
            if d.get("native"):
                require(root,"请选择工作区")
                f=it.inside(root,d["native"])
                require(f.is_file() and it.extension(f) in t["ext"] and it.extension(f) not in ("exe","cmd","bat","vbs","ps1","lnk","com","msi","scr"),"文件格式与软件不匹配")
                require(t["id"] not in ("mat","viv","ren","cubeide","imager"),"请在目标软件内部打开工程")
                if t["id"]=="lc" and it.extension(f) in ("eprj3","eprj2","eprj"):
                    args.extend(["open","--path"])
                args.append(str(f))
            elif root and t["id"] in ("ren","cubeide"):
                sub=it.inside(root,root/"ToolRuns"/(t["id"]+"_workspace"))
                sub.mkdir(parents=True,exist_ok=True)
                args+=["-data",str(sub)]
            elif root and t["id"]=="vscode":args.append(str(root))
            if t["id"]=="viv" and Path(t["path"]).suffix.lower()==".bat":
                os.startfile(t["path"])
            else:subprocess.Popen(args,cwd=Path(t["path"]).parent,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            return dict(message="已请求启动 "+t["name"])
        if op=="operation":
            require(root,"请先设置产品工作区")
            require(self.hardware.acquire(False),"有工程工具正在执行，请等待结束")
            try:
                fn=d["fn"]
                if fn=="build":
                    project=it.inside(root,d["native"])
                    result=it.build_keil(self.tools["keil"]["path"],project,root)
                elif fn=="cube":
                    require(d["platform"]=="stm32" or "stm32" in d.get("secondary",[]),"请先选择 STM32 平台")
                    result=it.cube(self.tools["mx"]["path"],root,d["part"],d["name"],self.tools["keil"]["path"] if d.get("build") else None)
                elif fn=="plate":
                    require(self.tools["sw"]["path"],"请先安装 SOLIDWORKS")
                    templates=Path(os.environ["PROGRAMDATA"])/"SOLIDWORKS"
                    files=sorted(templates.glob("SOLIDWORKS */templates/gb_part.prtdot"),reverse=True) or sorted(templates.glob("SOLIDWORKS */templates/*.prtdot"),reverse=True)
                    require(files and (it.ROOT/"SolidPlate.exe").is_file(),"未检测到 SOLIDWORKS 模板或本机建模组件")
                    part=it.newdir(root,"ToolRuns/Mechanical")/"MountPlate.SLDPRT"
                    args=[str(it.ROOT/"SolidPlate.exe"),str(part)]+[str(float(d[k])) for k in ("width","height","hole","margin","thickness")]+[str(files[0])]
                    call=subprocess.run(args,capture_output=True,creationflags=runner.HIDDEN,timeout=240)
                    result=call.stdout.decode("utf-8","replace").strip() or "SOLIDWORKS 未返回结果"
                    require(call.returncode==0 and part.is_file(),result)
                elif fn=="signals":result=it.make_eda(root,d["signals"],self.tools["lc"]["path"] if d.get("pro") else None,d.get("verify",False))
                elif fn=="dxf":result=it.make_dxf(root,*[float(d[k]) for k in ("width","height","hole","margin")])
                else:raise ValueError("未知工具")
                with self.engine.lock:
                    p=self.engine.jobs.get(d.get("pid"))
                    if p and p.get("workspace")==str(root):
                        if "未确认构建成功" in result or "回读未通过" in result:
                            design.record(p,"firmware" if fn in ("cube","build") else "hardware","工程工具 · "+fn,result)
                        log(p,"",result.splitlines()[0])
                        self.engine.save(p)
                return dict(message=result)
            except Exception as ex:
                with self.engine.lock:
                    p=self.engine.jobs.get(d.get("pid"))
                    if p and p.get("workspace")==str(root):
                        role={"build":"firmware","cube":"firmware","signals":"hardware","plate":"mechanical","dxf":"mechanical"}.get(d.get("fn"),"lead")
                        design.record(p,role,"工程工具 · "+d.get("fn",""),runner.short_error(str(ex)))
                        log(p,"","工程操作失败，已记录到项目复盘")
                        self.engine.save(p)
                raise
            finally:self.hardware.release()
        raise ValueError("未知功能")

def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    testing=len(sys.argv)==3 and sys.argv[1]=="--offline-test"
    if testing:
        skillhub.LOCAL=Path(sys.argv[2])/"local-skills"
        def offline():
            raise ValueError("离线测试不下载技能")
        skillhub.download=offline
    base=Path(sys.argv[2]) if len(sys.argv)==3 and sys.argv[1] in ("--offline-test","--data") else it.ROOT.parent/"data"
    app=Desktop(base,managed=True,demo=testing)
    output=threading.Lock()
    def answer(req):
        try:msg={"id":req["id"],"value":app.request(req["path"],req.get("data") or {})}
        except Exception as ex:
            msg={"id":req.get("id"),"error":str(ex)[:700] or "操作失败，请检查文件和路径"}
        with output:print(json.dumps(msg,ensure_ascii=True),flush=True)
    with ThreadPoolExecutor(max_workers=6) as workers:
        for line in sys.stdin:
            req=json.loads(line)
            if req.get("path")=="shutdown":break
            workers.submit(answer,req)
        with app.engine.lock:
            for token in app.consults.values():token.set()
    app.engine.close()
    if not app.engine.active:app.store.close()
if __name__=="__main__":main()
