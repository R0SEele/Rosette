"""Project decisions, report layouts and local, opt-in lessons."""
import re
import time
import uuid
from pathlib import Path
import domains
from team import require, text

ROUTES = {
    "mcu":["裸机 · 主循环与中断","FreeRTOS","RT-Thread","Zephyr","其他 RTOS"],
    "fpga":["Verilog RTL","SystemVerilog RTL","VHDL","软核与逻辑协同","HLS"],
    "soc":["嵌入式 Linux","Android","裸机","RTOS","Linux 与实时核协同"],
    "circuit":["原理图设计","原理图与 PCB","现有板改版"],
    "cad":["参数化建模","直接建模","装配与工程图"],
    "apps":["原生应用","跨平台应用","前后端分离","单体应用","命令行"],
    "robotics":["ROS 2","独立进程","实时控制与上位机协同"],
    "sim":["软件在环","硬件在环","离线仿真"],
}

def tool_status(modules,tools):
    statuses=[]
    for m in modules:
        target=m.get("tool","") or ("GOWIN" if m["family"]=="gowin" else "")
        if not target:continue
        def simple(s):return re.sub(r"[\s._-]","",s).casefold()
        matches=[t for t in tools.values() if domains.fits(t,m["family"]) and simple(target) and
                 (simple(t["name"])==simple(target) or (simple(target) in ("gowin","gowineda","高云","高云eda","gowinfpgadesigner","gwide") and t["id"]=="gowin"))]
        found=next((t for t in matches if t["path"]),None)
        statuses.append(dict(module=m["model"] or domains.FAMILIES[m["family"]],name=found["name"] if found else target,
                             state="detected" if found else "missing" if matches else "unknown"))
    return statuses

def questions(out):
    items=out.get("questions",[])
    require(isinstance(items,list) and len(items)<=5,"架构师每轮最多追问 5 个问题")
    result=[]
    for q in items:
        choices=q["options"]
        require(isinstance(choices,list) and len(choices)<=5,"每题最多 5 个建议选项")
        result.append(dict(question=text(q["question"],240),why=text(q["why"],320),
                       options=list(dict.fromkeys(text(o,100) for o in choices))))
    return result

def answer(p,data):
    a=data.get("notes")
    require(p["status"]=="clarifying" and data.get("rev")==p["rev"],"问题有变化，请重新核对")
    require(isinstance(a,dict) and set(a)=={str(i) for i in range(len(p["questions"]))},"请逐项回答架构师")
    replies=[dict(q,answer=text(a[str(i)],600)) for i,q in enumerate(p["questions"])]
    p.setdefault("decisions",[]).extend(replies)
    p["questions"]=[]
    p["status"]="planning"
    p["nodes"][0].update(state="pending",started=None,finished=None,error="")

def record(p,role,source,problem,suggestion=""):
    # Only a human-written rule is eligible for future prompts. Raw diagnostics stay in their project.
    p.setdefault("incidents",[]).insert(0,dict(id=uuid.uuid4().hex,time=int(time.time()*1000),role=role,
        source=source,problem=problem[:1200],suggestion=suggestion[:800],rule=""))

def lessons(jobs,p,role):
    def compatible(other,owner):
        current=domains.modules_for(p)
        previous=domains.modules_for(other)
        kinds={k for k,t in domains.TYPES.items() if owner in t["roles"]}
        return any((not kinds or a["kind"] in kinds) and a["family"]==b["family"] and a["family"]!="other" and
                   a.get("route","")==b.get("route","") for a in current for b in previous)
    rules=[]
    for other in jobs:
        for entry in other.get("incidents",[]):
            if not entry["rule"] or role not in ("lead","review",entry["role"]):continue
            if other["id"]!=p["id"] and not compatible(other,entry["role"]):continue
            rules.append((entry["time"],entry["role"],entry["rule"]))
    return [dict(role=r,rule=s) for r,s in list(dict.fromkeys((r,s) for _,r,s in sorted(rules,reverse=True)))[:8]]

BUILTINS={
    "delivery":dict(name="工程交付报告",body="# {{项目名称}}\n\n{{项目目标}}\n\n## 实现路线\n{{实现路线}}\n\n## 需求确认\n{{需求确认}}\n\n## 接口约定\n{{接口约定}}\n\n## 验收要求\n{{验收要求}}\n\n## 分工与交付\n{{交付清单}}\n\n## 独立审查\n{{审查结果}}"),
    "spec":dict(name="产品需求规格书",body="# {{项目名称}} · 产品需求规格书\n\n## 产品目标与边界\n{{项目目标}}\n\n## 已确认需求\n{{需求确认}}\n\n## 模块与技术方案\n{{实现路线}}\n\n## 外部接口与约束\n{{接口约定}}\n\n## 验收标准\n{{验收要求}}\n\n## 待复核事项\n{{审查结果}}"),
    "test":dict(name="验证与测试报告",body="# {{项目名称}} · 验证与测试报告\n\n## 被测模块\n{{实现路线}}\n\n## 判定标准\n{{验收要求}}\n\n## 各岗位验证记录\n{{交付清单}}\n\n## 审查与待实测项\n{{审查结果}}"),
    "architecture":dict(name="架构设计说明",body="# {{项目名称}} · 架构设计说明\n\n## 设计目标\n{{项目目标}}\n\n## 关键决策\n{{需求确认}}\n\n## 模块划分与路线\n{{实现路线}}\n\n## 接口契约\n{{接口约定}}\n\n## 实现与风险\n{{交付清单}}\n\n## 集成验收\n{{验收要求}}"),
}
FIELDS="项目名称 项目目标 实现路线 需求确认 接口约定 验收要求 交付清单 审查结果".split()
SLOT=re.compile(r"\{\{([^{}\n]+)\}\}")

def read_template(file):
    f=Path(file)
    require(f.is_file() and f.suffix.lower() in (".md",".txt"),"请选择 UTF-8 的 Markdown 或 TXT 模板")
    with f.open("rb") as stream:raw=stream.read(65537)
    require(len(raw)<=65536 and b"\0" not in raw,"请选择 64 KB 以内的文本模板")
    try:return raw.decode("utf-8-sig")
    except UnicodeError:raise ValueError("请将模板另存为 UTF-8 编码") from None

def template(name,body):
    body=text(body,16000)
    require("\0" not in body and all(x in FIELDS for x in SLOT.findall(body)),"请使用模板库列出的占位符")
    return dict(name=text(name,60),body=body)

def report(p):
    from team import ROLES
    items=[]
    for n in p["nodes"][1:-1]:
        r=n["result"]
        items.extend(["### "+n["title"]+" · "+ROLES[n["role"]][0],r["summary"]])
        if n.get("used_skills"):items.append("岗位技能　"+"、".join(n["used_skills"]))
        items.extend([", ".join(n["paths"]),r["verification"],r["risks"]])
    r=p["nodes"][-1]["result"]
    audit=[r["summary"],"静态审查通过" if r["passed"] else "草稿，需修改"]
    audit.extend(i["task"]+" "+i["reason"]+" "+i["fix"] for i in r["issues"])
    audit.append("仍需验证\n"+r["pending"])
    choices="\n\n".join(q["question"]+"\n\n"+q["answer"] for q in p.get("decisions",[]))
    routes="\n".join("- "+" · ".join(x for x in m.values() if x) for m in domains.describe(p))
    fields=dict(zip(FIELDS,[p["title"],p["goal"],routes,choices or "未单独追问",p["contract"],p["acceptance"],
                            "\n\n".join(filter(None,items)),"\n\n".join(audit)]))
    body=p.get("template",BUILTINS["delivery"])["body"]
    result=SLOT.sub(lambda match:fields[match[1]],body)
    if "{{审查结果}}" not in body:result+="\n\n## 独立审查\n"+fields["审查结果"]
    if p.get("removed_scope"):result+="\n\n## 本轮移除的任务\n"+"、".join(p["removed_scope"])
    return result+"\n"
