"""Small, persistent project scheduler. Every state transition takes the same lock."""
import copy, io, json, os, re, secrets, threading, time, zipfile, tempfile
import skillhub, design, quality, repair, verification, batches, shared, sessions, probes, multisim, contracts, environment
from pathlib import Path
import runner, delivery, assurance
from team import node, require, text, validate_plan, validate_work, validate_review, WORKERS, ROLES, validate_contracts, MAX_TASKS, MAX_PARALLEL, MAX_PATHS, MAX_QUESTIONS

def now(): return int(time.time()*1000)

def log(p, task, msg):
    p["updated"]=now()
    p["rev"]+=1
    p["events"].insert(0,dict(time=p["updated"],task=task,msg=msg))
    del p["events"][300:]

def usage_summary(p):
    u=p.get("token_usage",{})
    used=u.get("input_tokens",0)+u.get("output_tokens",0)
    limit=p.get("token_budget",0)
    return dict(used=used,limit=limit,remaining=max(0,limit-used) if limit else None,
                warning=bool(limit and used>=limit*.8),missing=u.get("missing",0))

def budget_exhausted(p):
    u=usage_summary(p)
    return u["limit"] and u["used"]>=u["limit"]

class BudgetPause(ValueError):
    """Stop before any new model request, even inside a paginated review."""

def local_only(p,key):
    return key=="review" and not p.get("improvement") and not p.get("budget_hold")

def add_usage(p,n,event):
    message=event.add_to(p)
    p.setdefault("turns",[]).append(dict(task=n["id"],role=n["role"],time=now(),model=runner.task_model(p,n),**event.counts))
    del p["turns"][:-500]
    return message+(" · 预算已用 80% 以上" if usage_summary(p)["warning"] else "")

def model_settings(data):
    overrides=data.get("role_models",{})
    require(isinstance(overrides,dict) and set(overrides)<=set(ROLES),"模型设置含未知岗位")
    levels=data.get("role_efforts",{})
    require(isinstance(levels,dict) and set(levels)<=set(ROLES),"思考强度设置含未知岗位")
    return dict(**({"effort":runner.effort_id(data["effort"])} if "effort" in data else {}),
                role_efforts={k:runner.effort_id(v,True) for k,v in levels.items() if v!=""},
                codex_model=runner.model_id(data.get("codex_model","")),
                role_models={k:runner.model_id(v) for k,v in overrides.items() if v!=""})

def draft(data):
    goal=text(data["goal"],8000)
    roles=data.get("roles",WORKERS)
    require(isinstance(roles,list) and roles and all(x in WORKERS for x in roles),"至少选择一个专业角色")
    limit=data.get("limit",2)
    require(type(limit) is int and 1<=limit<=MAX_PARALLEL,f"并行上限应为 1 到 {MAX_PARALLEL}")
    title=text(data.get("title",""),52,True) or goal.splitlines()[0][:24]
    rules=data.get("rules",{})
    require(isinstance(rules,dict) and set(rules)<=set(ROLES),"角色设置不正确")
    rules={r:text(v,1600,True) for r,v in rules.items() if v}
    initial_requirements=data.get("requirements",[])
    require(isinstance(initial_requirements,list),"需求验收表格式不正确")
    budget=data.get("token_budget",0)
    require(type(budget) is int and 0<=budget<=100000000,"用量上限须为非负整数，0 表示不限制")
    requested=contracts.normalize(initial_requirements,requests=True)
    lead=node("plan","lead","方案与接口",goal,"拆分可独立交付的任务，明确接口与验收条件。",[],[])
    mode=data.get("mode","auto")
    require(mode in ("auto","manual") and len(set(roles))==len(roles),f"请选择 1 至 {len(WORKERS)} 个不同的专业岗位")
    return dict(id=secrets.token_hex(8),target=quality.target(data),title=title,goal=goal,roles=roles,rules=rules,limit=limit,materials=text(data.get("materials",""),16000,True),
                workspace=data.get("workspace",""),mode=mode,board=text(data.get("board",""),120,True),platform=data.get("platform",""),secondary=data.get("secondary",[]),modules=data.get("modules",[]),references=data.get("references",[]),tools=data.get("tools",{}),
                template=data.get("template",design.BUILTINS["delivery"]),tool_status=data.get("tool_status",[]),
                **({"documents":data["documents"]} if "documents" in data else {}),
                requirements=[],requested_requirements=requested,cases=[],requirements_strict=bool(initial_requirements),
                token_budget=budget,permissions={},access_log=[],
                delivery_strict=bool(any("target" in m for m in data.get("modules",[])) or data.get("target","auto") not in ("auto","source","")) ,
                interfaces=[],questions=[],decisions=[],incidents=[],rounds=0,token_usage={},**model_settings(data),
                skill_auto=bool(data.get("skill_auto",True)),skill_choices={},skill_installed={},
                created=now(),updated=now(),status="planning",contract="",acceptance="",rev=0,events=[],nodes=[lead])

class Engine:
    def __init__(self,folder,execute=runner.execute,*,store=None,managed=False):
        self.store=store
        self.managed=managed
        self.root=Path(folder)
        self.root.mkdir(exist_ok=True,parents=True)
        self.execute=execute
        self.worker=sessions.execute
        self.tool_provider=lambda:{}
        self._env_cache=None
        self._summaries={}
        self.max_parallel=min(MAX_PARALLEL,max(2,(os.cpu_count() or 4)//2))
        self.lock=threading.RLock()
        self.jobs={}
        self.trash={}
        self.maintaining=set()
        self.active={}
        self.closing=False
        def legacy():
            for file in sorted(self.root.glob("*/project.json")):
                p=json.loads(file.read_text(encoding="utf-8"))
                require(file.parent.name==p["id"],"项目目录和编号不一致")
                yield p
        for p in (store.projects() if store else legacy()):
            if p.get("trashed"):
                self.trash[p["id"]]=p
                continue
            self.jobs[p["id"]]=p
            if p["status"] in ("planning","working","stopping"):
                p.pop("phase",None)
                for n in p["nodes"]:
                    if n["state"]=="active": n["state"]="pending"
                p["status"]="paused"
                log(p,"","上次运行被中断，可继续未完成的任务")
                self.save(p)

    def save(self,p):
        if self.store:return self.store.save(p)
        d=self.root/p["id"]
        d.mkdir(exist_ok=True)
        temp=d/"project.tmp"
        temp.write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding="utf-8")
        for attempt in range(5):
            try:
                os.replace(temp,d/"project.json")
                break
            except PermissionError:
                if attempt==4:raise
                time.sleep(.02*(attempt+1))

    def view(self,pid=None,rev=None):
        with self.lock:
            items=sorted(self.jobs.values(),key=lambda p:-p["created"])
            p=self.jobs.get(pid) if pid else next(iter(items),None)
            current=copy.deepcopy(p) if p and (str(p["rev"])!=rev or not pid) else None
            if current:
                for task in current["nodes"]:
                    if any(k.lower().endswith(".cir") for k in task["paths"]):
                        task["circuit_proposal"]=multisim.proposal(task)
                    task.pop("session",None)
                    if task.get("checkpoint"):
                        cache=task.pop("checkpoint")
                        task["batch_progress"]=f"独立副本已保存 {len(cache['drafts'])} 个文件"
                    if task.get("partial"):
                        task["batch_progress"]=batches.progress(task)
                        task.pop("partial")
            pending=[]
            def summary(job):
                item={k:job[k] for k in ("id","title","status","rev")}
                item["stage"]=repair.stage(job)
                if job.get("hold"):item["summary"]="待补充资料" if job["hold"]["kind"]=="input" else "等待构建核对" if job["hold"]["kind"]=="build" else "已暂停"
                elif job["status"] in ("ready","changes"):
                    cache=self._summaries.get(job["id"])
                    if cache and cache[0]==job["rev"]:item["summary"]=cache[1]
                    else:pending.append((item,current if current and job["id"]==current["id"] else copy.deepcopy(job)))
                elif job.get("budget_hold"):item["summary"]="预算已用完，已保留进度"
                return item
            env=None
            result=dict(quality=None,environment=env,trash=[{k:m[k] for k in ("id","title","status","rev","trashed")} for m in sorted(self.trash.values(),key=lambda j:-j["trashed"])],
                        projects=[summary(m) for m in items],project=current)

        if current:result["quality"]=quality.inspect(current)
        for item,snapshot in pending:
            item["summary"]=(result["quality"] if snapshot is current else quality.inspect(snapshot))["summary"]
            with self.lock:
                if len(self._summaries)>300:self._summaries.clear()
                self._summaries[item["id"]]=(item["rev"],item["summary"])
        if current:
            if not self._env_cache or time.monotonic()-self._env_cache[0]>12:
                self._env_cache=(time.monotonic(),self.tool_provider())
            result["environment"]=environment.preflight(current,self._env_cache[1])
            result["usage_summary"]=usage_summary(current)
        return result

    def prepare_skills(self,pid,rev,choices,auto,install,dispatch=False):
        with self.lock:
            p=self.jobs[pid]
            require(p["rev"]==rev and pid not in self.maintaining,"项目有新变化，请刷新后重试")
            require(p["status"] not in ("working","planning","stopping"),"等待任务结束或暂停后再调整技能")
            if dispatch:require(p["status"] in ("approval","paused","failed","ready","changes"),"项目状态已变化")
            self.maintaining.add(pid)
            candidate=copy.deepcopy(p)
        try:
            result=skillhub.prepare(candidate,choices,auto,install,dispatch)
            with self.lock:
                require(p["rev"]==rev and not self.closing,"项目有新变化，请重新检查技能")
                for k in ("skill_choices","skill_auto","skill_installed"):
                    if k in candidate:p[k]=candidate[k]
                if not dispatch:p.pop("undo_remove",None)
                if not result.get("ok",False):design.record(p,"lead","技能准备",result["message"])
                log(p,"",result["message"])
                self.save(p)
                result["rev"]=p["rev"]
                return result
        finally:
            with self.lock:self.maintaining.discard(pid)

    def purge(self,items,all_items=False):
        """Permanently remove only confirmed, app-owned records in the trash."""
        with self.lock:
            require(not self.closing and type(items) is list and items,"请选择要永久删除的项目")
            require(all_items or len(items)==1,"请分别确认项目")
            if all_items:require(len(items)==len(self.trash),"回收站已变化，请重新确认")
            targets={}
            root=self.root.resolve(strict=True)
            require(not self.root.is_symlink() and not self.root.is_junction(),"项目数据目录不能重定向")
            for item in items:
                pid=item.get("id") if isinstance(item,dict) else None
                require(isinstance(pid,str) and re.fullmatch("[0-9a-f]{16}",pid) and pid not in targets,"项目编号无效")
                old=self.trash.get(pid)
                require(old and old.get("trashed") and pid not in self.jobs and type(item.get("rev")) is int and item["rev"]==old["rev"],"项目已经恢复或有新变化，请刷新")
                require(pid not in self.maintaining and not any(x[0]==pid for x in self.active),"项目正在使用")
                if self.store:
                    targets[pid]=old
                    continue
                folder=root/pid
                require(not folder.is_symlink() and not folder.is_junction() and folder.resolve(strict=True)==folder,"项目目录异常，已停止删除")
                records=[]
                for f in folder.iterdir():
                    require(re.fullmatch(r"project\.(json|tmp)|(?:revision|before-delete)-[0-9]+\.json",f.name) and
                            f.is_file() and not f.is_symlink() and f.resolve()==f,"项目目录中有其他文件，已停止删除")
                    if f.name!="project.json":records.append(f)
                main=folder/"project.json"
                require(json.loads(main.read_text("utf8"))==old,"磁盘上的项目已变化，请重新打开墨玫")
                targets[pid]=(folder,records+[main])
            if self.store:
                self.store.purge(targets)
                for pid in targets:del self.trash[pid]
                return len(targets)
            for pid,(folder,records) in targets.items():
                for f in records:f.unlink()
                del self.trash[pid]
                folder.rmdir()
            return len(targets)

    def remove(self,pid,op,data):
        with self.lock:
            mapping=self.trash if op=="restore" else self.jobs
            require(pid in mapping,"项目不存在或已变更")
            old=mapping[pid]
            require(data.get("rev")==old["rev"],"项目已更新，请重新核对")
            require(pid not in self.maintaining and old["status"] not in ("planning","working","stopping") and not any(x[0]==pid for x in self.active),"请先停止运行中的项目")
            p=copy.deepcopy(old)
            if op=="trash":
                p["trashed"]=now()
                log(p,"","已移入回收站，工作区文件保持不变")
                self.save(p)
                self.trash[pid]=p
                del self.jobs[pid]
                return
            if op=="restore":
                p.pop("trashed",None)
                log(p,"","已从回收站恢复")
                self.save(p)
                self.jobs[pid]=p
                del self.trash[pid]
                return
            if op=="undo_remove":
                previous=p.get("undo_remove")
                require(type(previous) is int,"没有可撤销的删除")
                restored=self.store.read_snapshot(pid,"remove",previous) if self.store else json.loads((self.root/pid/f"before-delete-{previous}.json").read_text("utf8"))
                require(restored["id"]==pid and restored["rev"]==previous,"无法核对删除前版本")
                restored.update(rev=p["rev"],events=p["events"],incidents=p.get("incidents",[]),**model_settings(p))
                if "token_usage" in p:restored["token_usage"]=p["token_usage"]
                if "documents" in p and design.selected(restored)!=p["documents"]:
                    restored.update(documents=p["documents"],template=p.get("template",{}))
                    restored.pop("delivery",None)
                log(restored,"","已撤销删除，恢复原任务与审查记录")
                self.save(restored)
                self.jobs[pid]=restored
                return
            require(op=="remove_task" and p["status"]!="done","已验收的任务已锁定，可删除整个项目")
            workers=p["nodes"][1:-1]
            keys={n["id"] for n in workers}
            key=data.get("task")
            require(key in keys,"只可删除专业任务")
            removed={key}
            for n in workers:
                if removed.intersection(n["depends"]):removed.add(n["id"])
            require(removed==set(data.get("affected",[])),"请先核对所有受影响的任务")
            require(keys-removed,"所有专业任务均受影响，请删除整个项目或重新规划")
            keep=[n for n in workers if n["id"] not in removed]
            review=p["nodes"][-1]
            if p.get("improvement"):review.update(role="review",title="交叉审查")
            require(review["id"]=="review","未找到审查节点")
            review.update(depends=[n["id"] for n in keep if not any(n["id"] in x["depends"] for x in keep)],
                          state="pending",result=None,note="",started=None,finished=None,error="")
            names="、".join(n["title"] for n in workers if n["id"] in removed)
            p.setdefault("removed_scope",[]).extend(n["title"] for n in workers if n["id"] in removed)
            p["nodes"]=[p["nodes"][0],*keep,review]
            dropped=[r for r in p.get("requirements",[]) if r["owner"] in removed]
            if dropped:
                p["requirements"]=[r for r in p["requirements"] if r not in dropped]
                p.setdefault("contract_gaps",[]).extend(r for r in dropped if r["severity"]=="must")
                p["cases"]=[r for r in p.get("cases",[]) if r["requirement"] in {x["id"] for x in p["requirements"]}]
            p["interfaces"]=[r for r in p.get("interfaces",[]) if not removed.intersection((r["producer"],r["consumer"]))]
            p.pop("permissions",None)
            if p.get("required_checks"):
                p["required_checks"]={k:v for k,v in p["required_checks"].items()
                                      if any(probes.applicable(k,path) for t in keep for path in t["paths"])}
                kept_paths={name for t in keep for name in t["paths"]}
                for k,setting in list(p["required_checks"].items()):
                    if isinstance(setting,list):
                        kept=[path for path in setting if path in kept_paths]
                        if kept:p["required_checks"][k]=kept
                        else:p["required_checks"].pop(k)
                if "multi" in p["required_checks"]:
                    p["required_checks"]["multi"]={k:v for k,v in p["required_checks"]["multi"].items()
                                                   if any(k in t["paths"] for t in keep)}
            p.pop("shared",None)
            p["requests"]=[r for r in p.get("requests",[]) if not removed.intersection((r["from_task"],r["to"]))]
            p["engineering_notes"]=[r for r in p.get("engineering_notes",[]) if r["task"] not in removed]
            p["request_base"]=0
            available={t["id"] for t in skillhub.inspect_project(p)["items"]}
            p["skill_choices"]={k:v for k,v in p.get("skill_choices",{}).items() if k in available}
            p["skill_installed"]={k:v for k,v in p.get("skill_installed",{}).items() if k in available}
            if p.get("mode")=="manual":p["roles"]=list(dict.fromkeys(n["role"] for n in keep))
            p.pop("delivery",None)
            p.pop("build",None)
            repair.clear(p)
            p["status"]="approval" if old["status"]=="approval" else "paused"
            p["undo_remove"]=old["rev"]
            snapshot=self.root/pid/f"before-delete-{old['rev']}.json"
            if self.store:self.store.snapshot(old,"remove")
            else:snapshot.write_text(json.dumps(old,ensure_ascii=False),encoding="utf8")
            log(p,"","已删除任务 "+names+"，保留工作区原文件")
            self.save(p)
            self.jobs[pid]=p

    def create(self,data):
        p=draft(data)
        with self.lock:
            require(not self.closing,"服务正在停止")
            log(p,"plan","已收到目标，准备拆分任务")
            self.save(p)
            self.jobs[p["id"]]=p
            self.pump()
            return p["id"]

    def adopt(self,source,data):
        """Restore only validated text drafts in a new, unapproved job. Never trust a ZIP verdict."""
        p=draft(data)
        tasks=[]
        remap={}
        original=source["nodes"]
        if "_intake" in source:p["intake"]=copy.deepcopy(source["_intake"])
        for i,t in enumerate(original,1):
            key=f"T{i}"
            require(t["id"] not in remap and t["role"] in WORKERS,"包内任务编号重复或岗位不支持")
            remap[t["id"]]=key
            # Legacy exports did not store edges. Keep all earlier outputs available.
            deps=t.get("depends")
            if deps is None:deps=[m["id"] for m in original[:i-1]]
            require(isinstance(deps,list) and all(isinstance(k,str) and k in remap for k in deps),"包内任务依赖无效")
            require(all(k.startswith(t["role"]+"/") or k in p.get("intake",{}).get("digests",{}) for k in t["paths"]),"仅能接手按岗位目录分工的源码包")
            tasks.append(dict(id=key,role=t["role"],title=t["title"][:60] or ROLES[t["role"]][0]+"交付",
                              brief="延续已有代码，完成产品目标并修复审查遗漏。",check="核对接口及整机验收要求。",
                              paths=t["paths"].copy(),depends=[remap[k] for k in deps],module=t.get("module",""),
                              subsystem=t.get("subsystem",""),stage=t.get("stage","")))
        require(tasks,"未找到专业任务")
        if not p.get("intake"):repair.plan(p,tasks)
        contract=source["contract"][:5600]+"\n本轮按新项目的交付目标完成整机集成。旧范围及旧记录只作为参考。"
        p["contract"],p["acceptance"],nodes=validate_plan(dict(tasks=tasks,contract=contract,
            acceptance=source["acceptance"][:2800]+"\n本轮须满足 "+quality.TARGETS[p["target"]]),p["roles"],restored=True)
        import contracts
        p["requirements"] = contracts.normalize([
            dict(x,owner=remap.get(x.get("owner",""),"")) for x in source.get("requirements",[]) if isinstance(x,dict)
        ],nodes)
        p["interfaces"] = [dict(x,producer=remap.get(x.get("producer",""),""),consumer=remap.get(x.get("consumer",""),""))
                           for x in source.get("interfaces",[]) if isinstance(x,dict) and x.get("producer") in remap and x.get("consumer") in remap]
        p["requirements_strict"]=bool(p["requirements"])
        p["interfaces"]=contracts.interfaces(p["interfaces"],nodes)
        p["cases"]=contracts.cases(source.get("cases",[]),nodes,p["requirements"])
        delivery.validate_modules(p,nodes)
        p["nodes"][0]["state"]="done"
        p["nodes"]+=nodes
        issues=source["quality"]["issues"]
        require(all(i["task"] in remap for i in issues),"原审查的任务编号无法对应")
        notes=[dict(i,task=remap[i["task"]]) for i in issues]
        dirty={i["task"] for i in notes}
        for t,n in zip(original,nodes):
            files=[]
            for key in t["paths"]:
                content=source["_files"].get(key)
                require(isinstance(content,str) and "\ufffd" not in content and (not quality.gowin(p) or not key.lower().endswith((".fs",".hex"))),
                        "清单含有缺失或无法安全接手的文件 · "+key)
                files.append(dict(path=key,content=content))
            n["result"]=validate_work(dict(files=files,summary="接手的原始源码",risks="需重新审查",verification="原交付未验证"),n)
            n["state"]="done"
        if dirty:
            old_revision=quality.fingerprint(p)
            repair.invalidate(p,dirty,notes)
            p["repair"]=dict(round=1,owners=sorted(dirty),pending=notes[:20],seen=[],original_revision=old_revision)
        p["status"]="approval"
        p["adopted"]=True
        with self.lock:
            require(not self.closing,"服务正在停止")
            log(p,"plan","已建立独立修复副本，派工后重新集成与审查")
            self.save(p)
            self.jobs[p["id"]]=p
            if p.get("intake"):self.snapshot(p)
        return p["id"]

    def set_documents(self,pid,rev,choices,library,save_copy):
        with self.lock:
            p=self.jobs[pid]
            require(not self.closing and pid not in self.maintaining and p["rev"]==rev,"项目已更新，请重新核对文档")
            require(p["status"] not in ("planning","working","stopping") and not any(k[0]==pid for k in self.active),
                    "请先暂停项目并等待任务停止")
            docs=design.freeze(choices,library,p)
            updated=dict(p,documents=docs,template=docs.get("delivery",{}),events=p["events"].copy())
            complete=p["status"] in ("ready","changes","done")
            if docs!=design.selected(p):updated.pop("delivery",None)
            if complete:design.outputs(updated)  # Check rendering before saving any changes.
            if save_copy:
                require(complete and p.get("workspace"),"审查结束并指定工作区后才能另存交付")
                from integrations import publish
                updated["delivery"]=publish(updated)
            message=f"已选择 {len(docs)} 份交付文档"+("，新副本已保存到工作区" if save_copy else "")
            log(updated,"",message)
            self.save(updated)
            if "delivery" not in updated:p.pop("delivery",None)
            p.update(updated)
            return dict(message=message)

    def snapshot(self,p):
        if self.store:self.store.snapshot(p,"revise")
        else:(self.root/p["id"]/f"revision-{p['rev']}.json").write_text(json.dumps(p,ensure_ascii=False),encoding="utf8")

    def publish_passed(self,p):
        if not p.get("workspace") or not quality.inspect(p)["can_accept"]:return
        from integrations import publish
        try:
            p["delivery"]=publish(p)
            log(p,"review","已将本轮交付保存到工作区")
        except (OSError,ValueError) as err:
            p.pop("delivery",None)
            design.record(p,"lead","写入交付",str(err))
            log(p,"review","写入工作区失败，可重新保存 · "+str(err)[:150])

    def checked_turn(self,ctx,unit,notify,token):
        with self.lock:
            current=self.jobs.get(ctx["id"],ctx)
            if budget_exhausted(current):raise BudgetPause("已达项目 Token 预算，调整后可继续")
        return self.execute(ctx,unit,notify,token)

    def route_improvement(self,ctx,notify,token):
        request=dict(id="coordinate",role="lead",issues=[],improvement=ctx["improvement"])
        advice=self.checked_turn(ctx,request,notify,token)
        owners={n["id"] for n in ctx["nodes"] if n["paths"]}
        changes=[]
        require(isinstance(advice["instructions"],list) and 1<=len(advice["instructions"])<=MAX_TASKS,"架构师须指定优化任务")
        for item in advice["instructions"]:
            require(item["task"] in owners,"优化意见须对应已有任务")
            changes.append(dict(task=item["task"],reason="功能优化",fix=text(item["fix"],2000)))
        extra=repair.additions(ctx,advice.get("additions",[]))
        return changes,extra

    def local_validation(self,ctx,notify,token):
        """Work on a snapshot outside the scheduler lock. Nothing is committed on cancel."""
        tools=self.check_tools(ctx)
        ctx["toolchain"]=environment.chain(tools)
        ctx["environment"]=environment.preflight(ctx,tools,probe=True)
        proof=verification.static(ctx)
        proof["environment"]=ctx["environment"]
        proof["toolchain"]=ctx["toolchain"]
        files=quality.files_of(ctx)
        contracts.inspect_interfaces(ctx,files,proof)
        assurance.verify_benches(ctx,files,proof)
        if "workspace" in ctx["environment"]["missing"]:proof["blocked"]="产品工作区缺失、只读或空间不足"
        if ctx.get("collaboration"):
            count=shared.audit(ctx)
            proof["checks"].insert(0,f"共享工程 V{ctx['share_seq']} · 已核对 {count} 个文件的内容与上游版本")
        try:verification.simulate(ctx,tools,token,notify,proof)
        except (OSError,ValueError) as e:proof["blocked"]="请核对本机仿真环境 · "+runner.short_error(str(e))
        probes.simulation(ctx,proof)
        probes.run(ctx,tools,token,notify,proof)
        multisim.verify(ctx,tools,token,notify,proof)
        import workbench
        workbench.verify(ctx,tools,token,notify,proof)
        assurance.compare(ctx,files,token,notify,proof)
        if proof.get("blocked"):proof["simulation_block"]=True
        require(not token.is_set(),"已停止")
        ctx["validation"]=proof
        return proof

    def integrate(self,ctx,unit,notify,token):
        proof=self.local_validation(ctx,notify,token)
        tools=self.check_tools(ctx)
        with self.lock:
            if budget_exhausted(self.jobs.get(ctx["id"],ctx)):raise BudgetPause("本机复验已结束，等待独立审查")
        notify("正在独立复审" if ctx.get("repair") else "正在独立审查")
        out=batches.review(self.checked_turn,ctx,unit,notify,token)
        try:
            result=validate_review(out,ctx["nodes"],design.guidance(ctx))
            need=text(out.get("needs",""),500,True)
            extra=repair.additions(ctx,out.get("additions",[]))
        except ValueError as err:
            raise ValueError("审查意见需要修正 · "+str(err)) from err
        auto=repair.native_issues(ctx)+delivery.implementation_issues(ctx)
        if (not auto and not extra and result["passed"] and not need and not proof["issues"] and not proof.get("blocked")
                and quality.pending_builds(ctx,proof["revision"])):
            require(not token.is_set(),"已停止")
            try:
                if ctx.get("run_tools"):
                    for module in quality.pending_builds(ctx,proof["revision"]):
                        verification.build(ctx,tools,token,notify,proof,module)
                else:proof["blocked"]="可启用高云自动构建，或关联本轮位流与时序报告。"
            except (ValueError,OSError) as err:proof["blocked"]=runner.short_error(str(err))
        result["issues"].extend(proof["issues"]+auto)
        if need and not result["issues"]:
            result["issues"].append(dict(task=repair.owner(ctx),reason=need,fix="按补充资料完成集成并复核。"))
        for task,paths in extra.items():
            result["issues"].append(dict(task=task,reason="工程集成需要补充文件",fix="补齐并接入 "+"、".join(paths)))
        history=ctx.get("repair",{})
        unchanged=(history.get("failed_revision")==proof["revision"] and history.get("checks")==proof["checks"])
        if not result["issues"] and (unchanged or history.get("original_revision")==proof["revision"]) and history.get("pending"):
            result["issues"].extend(history["pending"])
        if ctx.get("baseline")==proof["revision"] and not result["issues"]:
            result["issues"].append(dict(task=ctx["optimizing"][0],reason="提交内容与优化前一致",fix="按最新补充要求落实功能优化。"))
        result["passed"]=not result["issues"]
        if result["issues"] and history.get("round",0)<repair.MAX_ROUNDS:
            sig=repair.signature(ctx,result["issues"])
            if sig in history.get("seen",[]) and not history.get("escalated") and not need:
                notify("架构师正在协调跨模块修复")
                unit=dict(role="lead",id="coordinate",issues=result["issues"])
                try:
                    advice=self.checked_turn(ctx,unit,notify,token)
                    owners={n["id"] for n in ctx["nodes"] if n["paths"]}
                    suggestions=[]
                    for item in advice["instructions"][:MAX_TASKS]:
                        require(item["task"] in owners,"协调意见引用未知任务")
                        suggestions.append(dict(task=item["task"],reason="架构师协调",fix=text(item["fix"],1800)))
                    extra=repair.additions(ctx,out.get("additions",[])+advice.get("additions",[]))
                    need=text(advice.get("needs",""),500,True)
                    result["issues"].extend(suggestions)
                except (ValueError,KeyError,TypeError,IndexError,AttributeError):
                    # Preserve validated review findings if the optional advice is malformed.
                    pass
                proof["escalated"]=True
            proof["signature"]=sig
        return result,proof,extra,need

    def finish_review(self,p,n,review):
        value,proof,extra,need=review
        n["result"]=value
        p["validation"]=proof
        p["toolchain"]=proof.get("toolchain",{})
        p["test_baseline"]=proof.get("test_baseline",p.get("test_baseline",{}))
        p.pop("phase",None)
        p.pop("hold",None)
        p.pop("build_candidate",None)
        p.pop("build_candidates",None)
        if "candidate" in proof:p["build_candidate"]=proof.pop("candidate")
        if "candidates" in proof:p["build_candidates"]=proof.pop("candidates")
        p["status"]="ready" if value["passed"] else "changes"
        for issue in value["issues"]:
            role=next(x["role"] for x in p["nodes"] if x["id"]==issue["task"])
            design.record(p,role,"审查退回 · "+issue["task"],issue["reason"],issue["fix"])
        log(p,"review",quality.inspect(p)["summary"])
        if value["issues"]:
            self.repair_project(p,extra,need)
        elif proof.get("blocked") or not quality.inspect(p)["can_accept"]:
            q=quality.inspect(p)
            wait_gowin=quality.pending_builds(p,proof["revision"]) and not proof.get("simulation_block")
            p["hold"]=dict(kind="build" if wait_gowin else "tool" if proof.get("blocked") else "evidence",
                           message=proof.get("blocked") or "待补齐 · "+"、".join(q["missing"])[:550])
            if p.get("workspace") and p["hold"]["kind"]=="build":
                from integrations import publish
                try:p["build_input"]=publish(p)
                except (ValueError,OSError) as err:design.record(p,"lead","保存构建输入",str(err))
            log(p,"review",p["hold"]["message"])
        else:
            p.pop("optimizing",None)
            p.pop("baseline",None)
            if p.get("repair"):
                for key in ("pending","benches","checks","failed_revision","original_revision"):p["repair"].pop(key,None)
            log(p,"review","交付检查通过，可以验收")
            self.publish_passed(p)

    def repair_project(self,p,extra=None,need="",note="",restart=False):
        review=p["nodes"][-1]["result"]
        issues=review["issues"] or repair.native_issues(p)
        proof=p.get("validation",{})
        history=p.get("repair",{})
        number=history.get("round",0)
        sig=proof.get("signature") or repair.signature(p,issues)
        stalled=history.get("escalated") and sig in history.get("seen",[])
        if not restart and (number>=repair.MAX_ROUNDS or stalled or (need and number and not proof.get("issues"))):
            kind="input" if need else "limit"
            message=need or ("方案调整后仍无进展，可更换模型后继续。" if stalled else "本次已修复 5 轮，可继续下一轮。")
            p["hold"]=dict(kind=kind,message=message,extra=extra or {})
            log(p,"review",message)
            return
        targets={i["task"] for i in issues}
        extra=copy.deepcopy(extra or {})
        missing=repair.integration_files(p,p["nodes"][1:-1])
        if missing and not p.get("removed_scope"):
            key=repair.owner(p)
            task=next(n for n in p["nodes"] if n["id"]==key)
            if task["role"]=="fpga":
                for path in missing:
                    if len(task["paths"])+len(extra.get(key,[]))>=MAX_PATHS:break
                    if path not in extra.get(key,[]):extra.setdefault(key,[]).append(path)
        targets.update(extra)
        if not targets:targets={"review"}
        self.snapshot(p)
        if restart:history={};number=0
        if note:
            p.setdefault("supplements",[]).append(note)
            del p["supplements"][:-6]
        dirty=repair.invalidate(p,targets,issues,extra)
        if issues or extra:
            history.update(round=number+1,owners=sorted(targets),affected=dirty,
                           pending=[dict(task=i["task"],reason=i["reason"][:420],fix=i["fix"][:420]) for i in issues[:20]],
                           benches=proof.get("benches",{}),checks=proof.get("checks",[]),
                           failed_revision=None if restart else proof.get("revision"),
                           seen=[*history.get("seen",[]),sig],escalated=not restart and bool(history.get("escalated") or proof.get("escalated")))
            p["repair"]=history
            log(p,"review",f"第 {number+1} 轮自动修复 · 已派给 "+"、".join(sorted(targets))+"，完成后自动复审")
        else:
            p.pop("repair",None)
            log(p,"review","正在重新核验当前工程和本机构建环境")

    def action(self,pid,op,data):
        with self.lock:
            require(not self.closing,"服务正在停止")
            if op=="purge":
                require(data.get("confirmed") is True,"请先确认永久删除")
                return self.purge([dict(id=pid,rev=data.get("rev"))])
            require(pid not in self.maintaining,"正在准备项目技能，请稍候")
            if op in ("trash","restore","remove_task","undo_remove"):return self.remove(pid,op,data)
            require(pid in self.jobs,"找不到项目")
            p=self.jobs[pid]
            status=p["status"]
            items={n["id"]:n for n in p["nodes"]}
            if op in ("budget","grant","revoke","evidence","save_answers"):
                require(data.get("rev")==p["rev"] and status not in ("planning","working","stopping","done"),"请等待本轮结束并刷新")
                candidate=copy.deepcopy(p)
                if op=="budget":
                    limit=data["token_budget"]
                    require(type(limit) is int and 0<=limit<=100000000,"请设置有效的 Token 预算")
                    candidate["token_budget"]=limit
                    candidate.pop("budget_hold",None)
                    msg="项目 Token 预算已更新"
                elif op=="grant":
                    require(data.get("confirmed") is True,"请核对授权范围")
                    assurance.grant(candidate,data["operation"],data.get("identity",""),data.get("minutes",60))
                    msg="已记录限时授权"
                elif op=="revoke":
                    candidate["permissions"]={}
                    assurance.audit(candidate,"all","撤销全部")
                    msg="已撤销项目操作权限"
                elif op=="save_answers":
                    require(status=="clarifying" and isinstance(data["notes"],dict),"当前没有待答问题")
                    candidate["answer_draft"]={str(i):text(data["notes"].get(str(i),""),2000,True) for i in range(len(p["questions"]))}
                    msg="已保存追问草稿"
                else:
                    delivery.attach(candidate,data)
                    assurance.audit(candidate,"evidence","关联实测记录")
                    msg="已关联本轮证据"
                    if candidate.get("hold",{}).get("kind")=="evidence":
                        candidate.pop("hold")
                        missing=quality.inspect(candidate)["missing"]
                        if missing:candidate["hold"]=dict(kind="evidence",message="仍需核对 · "+"、".join(missing)[:550])
                    self.publish_passed(candidate)
                log(candidate,"",msg)
                self.save(candidate)
                p.clear()
                p.update(candidate)
                return
            if op=="models":
                require(data.get("rev")==p["rev"],"项目已更新，请重新核对模型")
                require(status!="done","已验收项目的模型设置已锁定")
                require(status not in ("planning","working","stopping") and not any(k[0]==pid for k in self.active),
                        "请先暂停项目并等待任务停止，再修改模型")
                require("codex_model" in data and "role_models" in data,"请提供完整模型设置")
                settings=model_settings(data)
                if model_settings(p)!=settings:
                    candidate=dict(p,**settings,events=p["events"].copy())
                    log(candidate,"","已更新项目模型 · "+(candidate["codex_model"] or "跟随本机 Codex")+f" · {len(candidate['role_models'].keys()|candidate['role_efforts'].keys())} 个岗位单独指定")
                    self.save(candidate)
                    p.update(candidate)
                return
            elif op=="improve":
                require(status=="ready" and data.get("rev")==p["rev"] and quality.inspect(p)["can_accept"],"请先完成当前一轮交付")
                note=text(data.get("note",""),2000)
                self.snapshot(p)
                repair.clear(p)
                p["improvement"]=note
                p.setdefault("supplements",[]).append(note)
                del p["supplements"][:-6]
                repair.invalidate(p,{"review"},[])
                items["review"].update(role="lead",title="分配功能优化")
                log(p,"review","已由架构师接手功能优化")
            elif op=="answer":
                candidate=copy.deepcopy(p)
                images=design.answer(candidate,data)
                candidate.pop("answer_draft",None)
                log(candidate,"plan","已保存需求答复，架构师继续规划")
                if images:
                    require(self.store,"图片答复请使用桌面版")
                    self.store.save(candidate,images)
                else:self.save(candidate)
                p.update(candidate)
                self.pump()
                return
            elif op in ("lesson","decision"):
                require(data.get("rev")==p["rev"] and status not in ("working","planning","stopping"),"请等待任务结束或刷新项目")
                scope=data.get("scope") or "related"
                require(scope in ("project","related"),"请选择经验适用范围")
                rule=text(data["note"],500,op=="lesson")
                if op=="decision":
                    task=items.get(data["task"])
                    require(task and task["state"]=="done" and task.get("receipt",{}).get("decision"),"接口决策已变化，请刷新")
                    require(not any(c.get("decision_key")==[task["id"],task["edition"]] for c in p.get("incidents",[])),"该决策已收录，请在复盘中编辑")
                    design.record(p,task["role"],f"接口决策 · {task['id']} 第 {task['edition']} 版",task["receipt"]["decision"])
                    case=p["incidents"][0]
                    case["decision_key"]=[task["id"],task["edition"]]
                else:
                    case=next((c for c in p.get("incidents",[]) if c["id"]==data["task"]),None)
                    require(case,"没有找到该记录")
                case.update(rule=rule,scope=scope)
                log(p,"","已保存经验规则" if case["rule"] else "已停用经验规则")
            elif op=="stop":
                require(status in ("working","planning"),"当前没有运行中的任务")
                p["status"]="stopping"
                for (project,_),event in self.active.items():
                    if project==pid: event.set()
                log(p,"","正在停止本轮，已完成的交付将保留")
            elif op=="approve":
                require(status=="approval" and data.get("rev")==p["rev"],"方案已变化，请先刷新")
                candidate=copy.deepcopy(p)
                notes=data.get("notes",{})
                require(isinstance(notes,dict),"备注格式错误")
                edits=[(n,text(notes.get(n["id"],n.get("note","")),1200,True)) for n in candidate["nodes"] if n["paths"]]
                edges=shared.dependencies(candidate,data.get("dependencies") or {})
                changed={n["id"] for n,v in edits if n["state"]=="done" and (n["note"]!=v or edges[n["id"]]!=n["depends"])}
                shared.update_edges(candidate,edges)
                contracts.interfaces(candidate.get("interfaces",[]),candidate["nodes"])
                if data.get("runtime") is True:
                    require(data.get("confirmed_runtime") is True,"运行工程前请确认入口及本机权限")
                    assurance.grant(candidate,"runtime",minutes=120)
                if changed:repair.invalidate(candidate,changed,[])
                for n,v in edits: n["note"]=v
                checks=probes.policy(candidate,data.get("required_checks") or {})
                candidate.update(required_checks=checks,run_tools=data.get("run_tools") is True,collaboration=data.get("collaboration") is True,status="working")
                require("viv" not in checks or candidate["run_tools"],"请同时允许本机仿真")
                if candidate["collaboration"]:shared.snapshot(candidate)
                p.clear()
                p.update(candidate)
                log(p,"","方案已确认，按文件归属和依赖派工")
            elif op=="replan":
                require(status in ("approval","ready","changes") and data.get("rev",p["rev"])==p["rev"],"当前无法重新规划")
                note=text(data.get("note",""),2000)
                if status!="approval":
                    self.snapshot(p)
                    p.pop("delivery",None)
                    p.pop("build",None)
                    p["rounds"]=0
                repair.clear(p)
                n=items["plan"]
                n["previous"]={"contract":p["contract"],"acceptance":p["acceptance"],"tasks":[{k:m[k] for k in ("id","role","title","brief","paths","depends","check")} for m in p["nodes"] if m["paths"]]}
                n.update(state="pending",note=note,result=None)
                p.update(nodes=[n],status="planning",contract="",acceptance="",requirements=[],interfaces=[],cases=[],permissions={})
                for field in ("test_baseline","vendor_outputs","observations","toolchain","contract_gaps"):p.pop(field,None)
                for k in ("shared","requests","engineering_notes","request_base","interface_help","collaboration","required_checks"):p.pop(k,None)
                p.update(skill_choices={},skill_installed={})
                p.pop("removed_scope",None)
                log(p,"plan","已提交修改意见，重新规划")
            elif op=="resume":
                require(data.get("rev",p["rev"])==p["rev"],"项目已更新，请重新核对")
                require(status in ("failed","paused"),"当前无需重试")
                if p.get("interface_help"):note=text(data.get("note",""),2000)
                if p.get("collaboration") and data.get("compatibility") is not True:
                    shared.snapshot(p)
                if p.get("interface_help"):
                    p.setdefault("supplements",[]).append(note)
                    p.pop("interface_help",None)
                    p["request_base"]=len(p.get("requests",[]))
                if p.get("collaboration"):
                    if data.get("compatibility") is True:
                        p["collaboration"]=False
                        for task in p["nodes"]:
                            for field in ("checkpoint","session"):task.pop(field,None)
                        p.pop("shared",None)
                        log(p,"","已切换兼容模式，已提交成果保留")
                for n in p["nodes"]:
                    if n["state"]=="failed":
                        if "单任务交付超过" in n["error"] or "32000" in n["error"] or "单任务交付超过" in n.get("retry_hint",""):
                            n.pop("retry_hint",None)
                            n["small_batches"]=True
                            log(p,n["id"],"已切换为按文件分批续做，保留已完成任务")
                        n.update(state="pending",error="",retry_count=0)
                    n.pop("batch_run",None)
                p["status"]="planning" if len(items)==1 else "working"
                log(p,"","继续未完成的任务")
            elif op=="revise":
                require(status in ("changes","ready") and data.get("rev")==p["rev"],"先等待审查完成并刷新")
                key=data.get("task")
                require(key in items and items[key]["paths"],"需要选择专业任务")
                note=text(data.get("note",""),2000)
                self.snapshot(p)
                issues=(items["review"]["result"] or {}).get("issues",[])
                repair.clear(p)
                repair.invalidate(p,{key},issues)
                p["request_base"]=len(p.get("requests",[]))
                items[key]["note"]=note
                design.record(p,items[key]["role"],"人工退回 · "+key,note)
                p["status"]="working"
                log(p,key,"退回修改，将重新执行依赖此任务的工作与审查")
            elif op=="repair":
                require(status in ("changes","ready") and data.get("rev")==p["rev"] and not quality.inspect(p)["can_accept"],"请刷新当前工程后重试")
                note=text(data.get("note",""),2000,True)
                if "run_tools" in data:p["run_tools"]=data["run_tools"] is True
                self.repair_project(p,p.get("hold",{}).get("extra"),note=note,restart=True)
            elif op=="attach_build":
                build=quality.attach(p,data)
                if len(quality.flash_modules(p))==1:p["build"]=build
                else:p.setdefault("builds",{})[build["module"]]=build
                p.get("build_candidates",{}).pop(build["module"],None)
                if p.get("hold",{}).get("kind") in ("build","evidence"):p.pop("hold")
                if remaining:=quality.pending_builds(p):
                    p["hold"]=dict(kind="build",message="还需关联位流和时序 · "+"、".join(m["name"] for m in remaining))
                if not quality.inspect(p)["can_accept"] and not p.get("hold"):
                    p["hold"]=dict(kind="evidence",message="仍需核对 · "+"、".join(quality.inspect(p)["missing"])[:550])
                p.pop("build_candidate",None)
                if not remaining:p.pop("build_input",None)
                p.pop("delivery",None)
                log(p,"","已关联人工核对的本轮位流和时序报告，未验证实机")
                self.publish_passed(p)
            elif op=="accept":
                require(status=="ready" and data.get("rev")==p["rev"],"只有审查通过的当前版本可以验收")
                checks=quality.inspect(p)
                require(checks["can_accept"],"交付未达标 · "+checks["summary"]+" "+"、".join(checks["missing"]))
                try:quality.artifact_files(p)
                except (OSError,ValueError) as err:
                    if p.get("required_checks"):
                        p["hold"]=dict(kind="tool",message="交付文件已变化，请重新检查。"+runner.short_error(str(err)))
                        log(p,"review",p["hold"]["message"])
                        self.save(p)
                    raise
                p["status"]="done"
                log(p,"","已由用户确认验收 · "+checks["target"])
            else: raise ValueError("未知操作")
            p.pop("undo_remove",None)
            self.save(p)
            self.pump()

    def pump(self):
        if self.closing: return
        for p in self.jobs.values():
            pid=p["id"]
            running=sum(k[0]==pid for k in self.active)
            if p["status"]=="stopping" and not running:
                p["status"]="paused"
                log(p,"","已停止，可从未完成的任务继续")
                self.save(p)
            if p["status"] not in ("planning","working"): continue
            done={m["id"] for m in p["nodes"] if m["state"]=="done"}
            ready=[m for m in p["nodes"] if m["state"]=="pending" and (pid,m["id"]) not in self.active and set(m["depends"])<=done]
            if budget_exhausted(p):
                ready=[n for n in ready if local_only(p,n["id"])]
                if not running and not ready:
                    p.update(status="paused",budget_hold=True)
                    log(p,"","已达 Token 预算，调整额度后可继续，已完成成果保留")
                    self.save(p)
                if not ready:continue
            if not running and not ready and any(n["state"]=="failed" for n in p["nodes"]):
                p["status"]="failed"
                log(p,"","部分任务失败，已保留成功的成果")
                self.save(p)
                continue
            if self.managed:continue  # Rosette desktop uses the .NET scheduler.
            for n in ready:
                if running>=p["limit"] or len(self.active)>=self.capacity(): break
                self.start_task(p,n)
                running+=1

    def start_task(self,p,n):
        model=runner.task_model(p,n)
        n.update(state="active",error="",attempt=n["attempt"]+1,started=now(),finished=None,requested_model=model,requested_effort=runner.task_effort(p,n))
        if budget_exhausted(p):log(p,n["id"],"额度已用完，仅运行已获授权的本机复验")
        else:log(p,n["id"],f"{ROLES[n['role']][0]}开始工作 · 第 {n['attempt']} 次 · 模型 {model or '跟随本机 Codex'} · 思考 {n['requested_effort'] or '跟随本机'}")
        self.save(p)
        token=threading.Event()
        self.active[p["id"],n["id"]]=token
        threading.Thread(target=self.run,args=(p,n,token),daemon=True).start()

    def capacity(self):
        # Preserve the default of three global slots until the user requests more.
        requested=max((p["limit"] for p in self.jobs.values() if p["status"] in ("working","planning")),default=1)
        return min(self.max_parallel,max(3,requested))

    def queue(self):
        with self.lock:
            return [dict(id=p["id"],limit=p["limit"],capacity=self.capacity(),status=p["status"],nodes=[
                dict(id=n["id"],state=n["state"],depends=n["depends"]) for n in p["nodes"]])
                for p in self.jobs.values() if p["status"] in ("planning","working","stopping")]

    def dispatch(self,pid,key):
        with self.lock:
            p=self.jobs.get(pid)
            if self.closing or not p or p["status"] not in ("planning","working"):return False
            if (budget_exhausted(p) and not local_only(p,key)) or len(self.active)>=self.capacity() or sum(k[0]==pid for k in self.active)>=p["limit"]:return False
            n=next((t for t in p["nodes"] if t["id"]==key),None)
            done={m["id"] for m in p["nodes"] if m["state"]=="done"}
            if not n or (pid,key) in self.active or n["state"]!="pending" or not set(n["depends"])<=done:return False
            self.start_task(p,n)
            return True

    def check_tools(self,p):
        allowed=set(p.get("required_checks",{}))
        if p.get("run_tools"):allowed.update(("viv","gowin"))
        else:allowed.discard("viv")
        return {k:v for k,v in self.tool_provider().items() if k in allowed} if allowed else {}

    def run(self,p,n,token):
        key=n["id"]
        def remember(session,usage=None):
            with self.lock:
                if token.is_set():return
                n["session"]=session
                if usage:log(p,key,add_usage(p,n,usage))
                self.save(p)
        def checkpoint(state):
            with self.lock:
                require(not token.is_set(),"已停止")
                n["checkpoint"]=state
                log(p,key,f"已保存独立副本 · {len(state['drafts'])} 个文件")
                self.save(p)
        def notify(msg):
            with self.lock:
                if isinstance(msg,runner.TurnUsage):
                    msg=add_usage(p,n,msg)
                if not token.is_set():
                    if key=="review":
                        if msg.startswith(("正在运行整套","Multisim ·")):p["phase"]="simulating"
                        elif msg.startswith(("正在进行高云","Vivado 综合","生成工程并编译固件")):p["phase"]="building"
                        elif msg.startswith("架构师正在协调"):p["phase"]="coordinating"
                        elif msg.startswith("正在独立"):p.pop("phase",None)
                    log(p,key,msg)
                    self.save(p)
        validating=False
        partial=None
        receipt=None
        request=None
        clarification=None
        exhausted=False
        try:
            with self.lock:
                ctx=copy.deepcopy(p)
                if key=="plan":
                    ctx["_images"]=[self.store.picture(p['id'],seq) for q in p.get("decisions",[]) for seq in q.get("images",[])]
                unit=copy.deepcopy(n)
                ctx["lessons"]=design.lessons(self.jobs.values(),p,n["role"])
            if key=="review" and ctx.get("improvement"):
                validating=True
                value=self.route_improvement(ctx,notify,token)
                out=None
            elif key=="review":
                try:value=self.integrate(ctx,unit,notify,token)
                except (TypeError,KeyError,IndexError,AttributeError):
                    validating=True
                    raise
                out=None
            elif unit["paths"] and ctx.get("collaboration"):
                tools=self.check_tools(ctx)
                unit["_xsim"]="viv" in tools
                with tempfile.TemporaryDirectory(prefix="Rosette-"+key+"-") as folder:
                    desk=shared.Copy(ctx,unit,folder,checkpoint,notify,token,tools)
                    def budget_guard():
                        with self.lock:
                            if budget_exhausted(p):raise BudgetPause("已达用量上限")
                    budget_guard()
                    desk.budget_guard=budget_guard
                    report=self.worker(desk,remember)
                    validating=True
                    out,receipt=desk.finish(report)
                    if receipt is None:
                        try:request=shared.dialogue(ctx,unit,out,self.checked_turn,notify,token)
                        except shared.RoundLimit as err:
                            clarification=str(err)
                            validating=False
                            raise
            else:out=self.checked_turn(ctx,unit,notify,token)
            validating=True
            queries=design.questions(out) if key=="plan" else []
            if queries:
                require(ctx.get("rounds",0)<MAX_QUESTIONS and out.get("tasks")==[],"追问与分工不能同时提交，或超出五轮追问")
            elif key=="plan":
                if ctx.get("workspace"):
                    for task in out["tasks"]:
                        prefix=task["role"]+"/"
                        task["paths"]=[x if x.startswith(prefix) else prefix+x for x in task["paths"]]
                repair.plan(ctx,out["tasks"])
                value=validate_plan(out,ctx["roles"])
                delivery.validate_modules(ctx,value[2])
                requirements,interfaces=validate_contracts(out,value[2])
                cases=contracts.cases(out.get("cases",[]),value[2],requirements)
                if "requirements" in out:require(any(r["severity"]=="must" for r in requirements),"缺少必需验收项")
                for requested in ctx.get("requested_requirements",[]):
                    matched=next((r for r in requirements if r["id"]==requested["id"]),None)
                    require(matched and all(matched[k]==requested[k] for k in ("title","severity","kind","acceptance","method")),
                            "用户指定的验收要求不能删除或降低 · "+requested["id"])
                if multisim.requested(ctx):
                    require(any(path.lower().endswith(".cir") for t in value[2] for path in t["paths"]),
                            "指定了 Multisim，请分配 .cir 网表并在任务 check 中列出测量条件")
                if quality.gowin(ctx):
                    require(not any(k.lower().endswith((".fs",".hex")) for t in value[2] for k in t["paths"]),"位流只能由工程工具生成，禁止分派为文本文件")
                if ctx.get("mode")=="manual":
                    require({m["role"] for m in value[2][:-1]}==set(ctx["roles"]),"架构师未覆盖所有指定岗位，已停止派工。请重试。")
            elif key!="review" and request is None:value,partial=batches.collect(out,unit)
            failure=None
        except BudgetPause:
            failure=None
            exhausted=True
        except Exception as e:
            if isinstance(e,(KeyError,IndexError,TypeError,AttributeError)):
                failure="返回字段不符合项目约定，请重试或简化目标"
            else: failure=runner.short_error(str(e)) or "执行异常"
        with self.lock:
            self.active.pop((p["id"],key),None)
            n["finished"]=now()
            if key=="review":p.pop("phase",None)
            if exhausted and not token.is_set():
                n.update(state="pending",error="",result=None)
                if key=="review" and ctx.get("validation") and not ctx.get("improvement"):
                    proof=ctx["validation"]
                    proof["local_only"]=True
                    p.update(validation=proof,toolchain=ctx.get("toolchain",{}),test_baseline=proof.get("test_baseline",{}))
                    log(p,key,f"本机复验已记录 · {len(proof['checks'])} 项记录，{len(proof['issues'])} 项问题，在线终审未完成")
                self.save(p)
                if key=="review":
                    p.update(budget_hold=True,status="paused")
                    log(p,key,"已达到用量上限，未继续调用模型")
                    self.save(p)
                self.pump()
                return
            if not token.is_set() and clarification:p["interface_help"]=clarification
            if not token.is_set() and not failure and receipt is not None:
                try:shared.commit(p,n,value,receipt)
                except (ValueError,OSError) as err:
                    failure=runner.short_error(str(err))
                    validating=False
            if not token.is_set() and not failure and request is not None:
                try:
                    dirty=shared.request(p,n,request)
                    for other in dirty:
                        if cancel:=self.active.get((p["id"],other)):cancel.set()
                    label={"request":"请求修改","depend":"补充依赖","ask":"已向上游核实","arbitrate":"架构师已协调"}[request["action"]]
                    log(p,key,key+" "+label+" "+request["target"]+" · "+request["path"]+" · "+request["reason"][:160])
                    self.save(p)
                    self.pump()
                    return
                except shared.RoundLimit as err:
                    failure=p["interface_help"]=str(err)
                    validating=False
                except (ValueError,TypeError,KeyError) as err:failure=runner.short_error(str(err))
            if token.is_set():
                n.update(state="pending",error="")
                log(p,key,"已停止，已保存的草稿会在继续时使用" if n.get("partial") or n.get("checkpoint") else "已停止，未采用本次未完成的结果")
            elif failure and (validating or "结构化结果" in failure or "审查结论" in failure or "审查意见" in failure) and n.get("retry_count",0)<repair.MAX_RETRIES:
                n.update(state="pending",retry_count=n.get("retry_count",0)+1,retry_hint=failure)
                design.record(p,n["role"],"重新提交 · "+key,failure)
                if n["paths"] and p.get("collaboration"):log(p,key,"已请原作者继续修正 · "+failure[:130])
                else:log(p,key,"已保留进度，正在请负责人重交当前批次" if n.get("partial") else "已请负责人按交付格式重新提交")
            elif failure:
                n.update(state="failed",error=failure)
                design.record(p,n["role"],"任务失败 · "+key,failure)
                log(p,key,"失败 · "+failure)
            elif partial:
                n.update(partial=partial,state="pending",batch_run=n.get("batch_run",0)+1)
                n.pop("retry_hint",None)
                n.pop("retry_count",None)
                log(p,key,batches.progress(n)+" · 待补 "+batches.pending(n)[0])
                if n["batch_run"]>=batches.MAX_BATCHES:
                    n.update(state="failed",error="已保存 24 批，点击继续可从原位置续写")
                    log(p,key,n["error"])
            elif queries:
                n["state"]="clarifying"
                p.update(status="clarifying",questions=queries,rounds=p.get("rounds",0)+1)
                log(p,key,f"架构师有 {len(queries)} 个问题，等待你补充需求")
            else:
                n["state"]="done"
                n.pop("retry_hint",None)
                n.pop("retry_count",None)
                n.pop("previous",None)
                n.pop("review_notes",None)
                if key=="plan":
                    p["contract"],p["acceptance"],others=value
                    p["requirements"],p["interfaces"]=requirements,interfaces
                    p["requirements_strict"]=bool(requirements)
                    p["cases"]=cases
                    for task,raw in zip(others,out["tasks"]):
                        task["skill_hints"]=skillhub.valid_hints(raw.get("skills",[]),task["role"])
                    p["nodes"]=[n]+others
                    p["status"]="approval"
                    log(p,key,"文件归属与依赖检查通过，等待确认方案")
                elif key=="review" and p.get("improvement"):
                    changes,extra=value
                    n.update(role="review",title="交叉审查")
                    targets={change["task"] for change in changes}|set(extra)
                    p.pop("improvement")
                    p["baseline"]=quality.fingerprint(p)
                    p["optimizing"]=sorted(targets)
                    repair.invalidate(p,targets,changes,extra)
                    log(p,key,"已将功能优化分配给 "+"、".join(sorted(targets))+"，完成后自动复审")
                elif key=="review":
                    try:self.finish_review(p,n,value)
                    except (OSError,ValueError) as err:
                        p.update(status="working")
                        n.update(state="failed",result=None,error=runner.short_error(str(err)))
                        log(p,key,"未能保存修复记录，请重试")
                else:
                    if n.get("partial"):
                        log(p,key,f"已合并 {n['partial']['number']+1} 批，文件清单与归属检查通过")
                    for field in ("partial","batch_run","small_batches","checkpoint"):n.pop(field,None)
                    n["result"]=value
                    n["used_skills"]=[k for k,v in ctx.get("skill_installed",{}).items() if n["role"] in v["roles"]]
                    log(p,key,f"已提交 {len(n['paths'])} 个文件，等待独立审查")
            self.save(p)
            self.pump()

    def close(self):
        with self.lock:
            self.closing=True
            for token in self.active.values(): token.set()
        for _ in range(100):
            if not self.active: break
            time.sleep(.1)

    def bundle(self,pid):
        with self.lock:
            p=copy.deepcopy(self.jobs[pid])
        require(p["status"] in ("ready","done","changes"),"请等待审查完成后再导出")
        data=io.BytesIO()
        with zipfile.ZipFile(data,mode="w",compression=zipfile.ZIP_DEFLATED) as z:
            for n in p["nodes"][1:-1]:
                for f in n["result"]["files"]:
                    z.writestr("deliverables/"+f["path"],f["content"].encode("utf-8"))
            from integrations import manifest
            artifacts=quality.artifact_files(p)
            info=manifest(p)
            info["outputs"]={path:delivery.sha(raw) for path,raw in artifacts.items()}
            z.writestr(".rosette-report.json",json.dumps(info,ensure_ascii=False,indent=2))
            for path,raw in artifacts.items():z.writestr(path,raw)
            for path,body in design.outputs(p).items():
                z.writestr(path,body.encode("utf-8"))
        raw=data.getvalue()
        assurance.verify_bundle(p,raw)
        return raw
