"""Small, persistent project scheduler. Every state transition takes the same lock."""
import copy, io, json, os, re, secrets, threading, time, zipfile
import skillhub, design
from pathlib import Path
import runner
from team import node, require, text, validate_plan, validate_work, validate_review, WORKERS, ROLES

def now(): return int(time.time()*1000)

def log(p, task, msg):
    p["updated"]=now()
    p["rev"]+=1
    p["events"].insert(0,dict(time=p["updated"],task=task,msg=msg))
    del p["events"][300:]

def draft(data):
    goal=text(data["goal"],8000)
    roles=data.get("roles",WORKERS)
    require(isinstance(roles,list) and roles and all(x in WORKERS for x in roles),"至少选择一个专业角色")
    limit=data.get("limit",2)
    require(type(limit) is int and 1<=limit<=3,"并行上限应为 1 到 3")
    title=text(data.get("title",""),52,True) or goal.splitlines()[0][:24]
    rules=data.get("rules",{})
    require(isinstance(rules,dict) and set(rules)<=set(ROLES),"角色设置不正确")
    rules={r:text(v,1600,True) for r,v in rules.items() if v}
    lead=node("plan","lead","方案与接口",goal,"拆分可独立交付的任务，明确接口与验收条件。",[],[])
    mode=data.get("mode","auto")
    require(mode in ("auto","manual") and (mode!="manual" or len(roles)<=6),"手动团队最多选择 6 个专业岗位")
    return dict(id=secrets.token_hex(8),title=title,goal=goal,roles=roles,rules=rules,limit=limit,materials=text(data.get("materials",""),16000,True),
                workspace=data.get("workspace",""),mode=mode,board=text(data.get("board",""),120,True),platform=data.get("platform",""),secondary=data.get("secondary",[]),modules=data.get("modules",[]),references=data.get("references",[]),tools=data.get("tools",{}),
                template=data.get("template",design.BUILTINS["delivery"]),tool_status=data.get("tool_status",[]),
                questions=[],decisions=[],incidents=[],rounds=0,
                skill_auto=bool(data.get("skill_auto",True)),skill_choices={},skill_installed={},
                created=now(),updated=now(),status="planning",contract="",acceptance="",rev=0,events=[],nodes=[lead])

class Engine:
    def __init__(self,folder,execute=runner.execute,*,store=None,managed=False):
        self.store=store
        self.managed=managed
        self.root=Path(folder)
        self.root.mkdir(exist_ok=True,parents=True)
        self.execute=execute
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
        os.replace(temp,d/"project.json")

    def view(self,pid=None,rev=None):
        with self.lock:
            items=sorted(self.jobs.values(),key=lambda p:-p["created"])
            p=self.jobs.get(pid) if pid else next(iter(items),None)
            return dict(trash=[{k:m[k] for k in ("id","title","status","rev","trashed")} for m in sorted(self.trash.values(),key=lambda j:-j["trashed"])],
                        projects=[{k:m[k] for k in ("id","title","status","rev")} for m in items],
                        project=copy.deepcopy(p) if p and (str(p["rev"])!=rev or not pid) else None)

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
                restored.update(rev=p["rev"],events=p["events"],incidents=p.get("incidents",[]))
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
            require(review["id"]=="review","未找到审查节点")
            review.update(depends=[n["id"] for n in keep if not any(n["id"] in x["depends"] for x in keep)],
                          state="pending",result=None,note="",started=None,finished=None,error="")
            names="、".join(n["title"] for n in workers if n["id"] in removed)
            p.setdefault("removed_scope",[]).extend(n["title"] for n in workers if n["id"] in removed)
            p["nodes"]=[p["nodes"][0],*keep,review]
            available={t["id"] for t in skillhub.inspect_project(p)["items"]}
            p["skill_choices"]={k:v for k,v in p.get("skill_choices",{}).items() if k in available}
            p["skill_installed"]={k:v for k,v in p.get("skill_installed",{}).items() if k in available}
            if p.get("mode")=="manual":p["roles"]=list(dict.fromkeys(n["role"] for n in keep))
            p.pop("delivery",None)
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
            if op=="answer":
                design.answer(p,data)
                log(p,"plan","已保存需求答复，架构师继续规划")
            elif op=="lesson":
                require(data.get("rev")==p["rev"] and status not in ("working","planning","stopping"),"请等待任务结束或刷新项目")
                case=next((c for c in p.get("incidents",[]) if c["id"]==data["task"]),None)
                require(case,"没有找到该记录")
                case["rule"]=text(data["note"],500,True)
                log(p,"","已保存经验规则" if case["rule"] else "已停用经验规则")
            elif op=="stop":
                require(status in ("working","planning"),"当前没有运行中的任务")
                p["status"]="stopping"
                for (project,_),event in self.active.items():
                    if project==pid: event.set()
                log(p,"","正在停止本轮，已完成的交付将保留")
            elif op=="approve":
                require(status=="approval" and data.get("rev")==p["rev"],"方案已变化，请先刷新")
                notes=data.get("notes",{})
                require(isinstance(notes,dict),"备注格式错误")
                edits=[(n,text(notes.get(n["id"],""),1200,True)) for n in p["nodes"] if n["paths"]]
                for n,v in edits: n["note"]=v
                p["status"]="working"
                log(p,"","方案已确认，按文件归属和依赖派工")
            elif op=="replan":
                require(status=="approval","当前无法重新规划")
                n=items["plan"]
                note=text(data.get("note",""),2000)
                n["previous"]={"contract":p["contract"],"acceptance":p["acceptance"],"tasks":[{k:m[k] for k in ("id","role","title","brief","paths","depends","check")} for m in p["nodes"] if m["paths"]]}
                n.update(state="pending",note=note,result=None)
                p.update(nodes=[n],status="planning",contract="",acceptance="")
                p.update(skill_choices={},skill_installed={})
                p.pop("removed_scope",None)
                log(p,"plan","已提交修改意见，重新规划")
            elif op=="resume":
                require(data.get("rev",p["rev"])==p["rev"],"项目已更新，请重新核对")
                require(status in ("failed","paused"),"当前无需重试")
                for n in p["nodes"]:
                    if n["state"]=="failed":
                        n.update(state="pending",error="")
                p["status"]="planning" if len(items)==1 else "working"
                log(p,"","继续未完成的任务")
            elif op=="revise":
                require(status in ("changes","ready") and data.get("rev")==p["rev"],"先等待审查完成并刷新")
                key=data.get("task")
                require(key in items and items[key]["paths"],"需要选择专业任务")
                note=text(data.get("note",""),2000)
                # Keep a full snapshot before invalidating descendants.
                if self.store:self.store.snapshot(p,"revise")
                else:(self.root/pid/f"revision-{p['rev']}.json").write_text(json.dumps(p,ensure_ascii=False),encoding="utf-8")
                p.pop("delivery",None)
                dirty={key}
                for n in p["nodes"]:
                    if dirty.intersection(n["depends"]): dirty.add(n["id"])
                    if n["id"] in dirty:
                        if n["id"]==key:
                            n["previous"]=n["result"]
                            n["note"]=note
                        n.update(state="pending",result=None,started=None,finished=None)
                design.record(p,items[key]["role"],"人工退回 · "+key,note)
                p["status"]="working"
                log(p,key,"退回修改，将重新执行依赖此任务的工作与审查")
            elif op=="accept":
                require(status=="ready" and data.get("rev")==p["rev"],"只有审查通过的当前版本可以验收")
                p["status"]="done"
                log(p,"","已由用户确认验收")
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
            ready=[m for m in p["nodes"] if m["state"]=="pending" and set(m["depends"])<=done]
            if not running and not ready and any(n["state"]=="failed" for n in p["nodes"]):
                p["status"]="failed"
                log(p,"","部分任务失败，已保留成功的成果")
                self.save(p)
                continue
            if self.managed:continue  # Rosette desktop uses the .NET scheduler.
            for n in ready:
                if running>=p["limit"] or len(self.active)>=3: break
                self.start_task(p,n)
                running+=1

    def start_task(self,p,n):
        n.update(state="active",error="",attempt=n["attempt"]+1,started=now(),finished=None)
        log(p,n["id"],f"{ROLES[n['role']][0]}开始工作 · 第 {n['attempt']} 次")
        self.save(p)
        token=threading.Event()
        self.active[p["id"],n["id"]]=token
        threading.Thread(target=self.run,args=(p,n,token),daemon=True).start()

    def queue(self):
        with self.lock:
            return [dict(id=p["id"],limit=p["limit"],status=p["status"],nodes=[
                dict(id=n["id"],state=n["state"],depends=n["depends"]) for n in p["nodes"]])
                for p in self.jobs.values() if p["status"] in ("planning","working","stopping")]

    def dispatch(self,pid,key):
        with self.lock:
            p=self.jobs.get(pid)
            if self.closing or not p or p["status"] not in ("planning","working"):return False
            if len(self.active)>=3 or sum(k[0]==pid for k in self.active)>=p["limit"]:return False
            n=next((t for t in p["nodes"] if t["id"]==key),None)
            done={m["id"] for m in p["nodes"] if m["state"]=="done"}
            if not n or n["state"]!="pending" or not set(n["depends"])<=done:return False
            self.start_task(p,n)
            return True

    def run(self,p,n,token):
        key=n["id"]
        def notify(msg):
            with self.lock:
                if not token.is_set():
                    log(p,key,msg)
                    self.save(p)
        try:
            with self.lock:
                ctx=copy.deepcopy(p)
                unit=copy.deepcopy(n)
                ctx["lessons"]=design.lessons(self.jobs.values(),p,n["role"])
            out=self.execute(ctx,unit,notify,token)
            queries=design.questions(out) if key=="plan" else []
            if queries:
                require(ctx.get("rounds",0)<2 and out.get("tasks")==[],"追问与分工不能同时提交，或超出两轮追问")
            elif key=="plan":
                if ctx.get("workspace"):
                    for task in out["tasks"]:
                        prefix=task["role"]+"/"
                        task["paths"]=[x if x.startswith(prefix) else prefix+x for x in task["paths"]]
                value=validate_plan(out,ctx["roles"])
                if ctx.get("mode")=="manual":
                    require({m["role"] for m in value[2][:-1]}==set(ctx["roles"]),"架构师未覆盖所有指定岗位，已停止派工。请重试。")
            elif key=="review": value=validate_review(out,ctx["nodes"])
            else: value=validate_work(out,unit)
            failure=None
        except Exception as e:
            if isinstance(e,(KeyError,IndexError,TypeError,AttributeError)):
                failure="返回字段不符合项目约定，请重试或简化目标"
            else: failure=runner.short_error(str(e)) or "执行异常"
        with self.lock:
            self.active.pop((p["id"],key),None)
            n["finished"]=now()
            if token.is_set():
                n.update(state="pending",error="")
                log(p,key,"已停止，未采用本次未完成的结果")
            elif failure:
                n.update(state="failed",error=failure)
                design.record(p,n["role"],"任务失败 · "+key,failure)
                log(p,key,"失败 · "+failure)
            elif queries:
                n["state"]="clarifying"
                p.update(status="clarifying",questions=queries,rounds=p.get("rounds",0)+1)
                log(p,key,f"架构师有 {len(queries)} 个问题，等待你补充需求")
            else:
                n["state"]="done"
                n.pop("previous",None)
                if key=="plan":
                    p["contract"],p["acceptance"],others=value
                    for task,raw in zip(others,out["tasks"]):
                        task["skill_hints"]=skillhub.valid_hints(raw.get("skills",[]),task["role"])
                    p["nodes"]=[n]+others
                    p["status"]="approval"
                    log(p,key,"文件归属与依赖检查通过，等待确认方案")
                elif key=="review":
                    n["result"]=value
                    p["status"]="ready" if value["passed"] else "changes"
                    for issue in value["issues"]:
                        owner=next(x["role"] for x in p["nodes"] if x["id"]==issue["task"])
                        design.record(p,owner,"审查退回 · "+issue["task"],issue["reason"],issue["fix"])
                    log(p,key,"静态审查通过，等待验收" if value["passed"] else "发现阻塞问题，需退回修改")
                    if p.get("workspace"):
                        from integrations import publish
                        try:
                            p["delivery"]=publish(p)
                            log(p,key,"本轮文件已按模块写入工作区")
                        except (OSError,ValueError) as err:
                            p.pop("delivery",None)
                            design.record(p,"lead","写入交付",str(err))
                            log(p,key,"写入工作区失败，可重新保存 · "+str(err)[:150])
                else:
                    n["result"]=value
                    n["used_skills"]=[k for k,v in ctx.get("skill_installed",{}).items() if n["role"] in v["roles"]]
                    log(p,key,f"已交付 {len(n['paths'])} 个文件，清单校验通过")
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
            z.writestr("REPORT.md",design.report(p).encode("utf-8"))
        return data.getvalue()
