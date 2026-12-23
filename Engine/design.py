"""Project decisions, report layouts and local, opt-in lessons."""
import re
import base64,struct,zlib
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
                 any(simple(target)==simple(x) for x in [t["name"],*t.get("aliases",[])])]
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

def read_image(encoded):
    require(isinstance(encoded,str) and len(encoded)<=5600000,"每张答复图片最多 4 MB")
    try:png=base64.b64decode(encoded,validate=True)
    except ValueError:raise ValueError("图片数据无效") from None
    require(len(png)<=4*1024*1024 and png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            and png.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"),"请重新选择有效的图片")
    width,height=struct.unpack_from(">II",png,16)
    require(0<width<=1600 and 0<height<=1600,"答复图片尺寸超限")
    pos=8
    has_pixels=False
    while pos<len(png):
        require(pos+12<=len(png),"图片不完整")
        size=struct.unpack_from(">I",png,pos)[0]
        end=pos+8+size
        require(end+4<=len(png) and zlib.crc32(png[pos+4:end])==struct.unpack_from(">I",png,end)[0],"图片校验失败")
        if png[pos+4:pos+8]==b"IDAT" and size:has_pixels=True
        pos=end+4
    require(has_pixels,"图片没有像素数据")
    return png

def answer(p,data):
    a=data.get("notes")
    require(p["status"]=="clarifying" and data.get("rev")==p["rev"],"问题有变化，请重新核对")
    require(isinstance(a,dict) and set(a)=={str(i) for i in range(len(p["questions"]))},"请逐项回答架构师")
    attachments=data.get("images",{})
    require(isinstance(attachments,dict) and set(attachments)<=set(a),"图片与问题不匹配")
    replies=[]
    images={}
    seq=sum(len(q.get("images",[])) for q in p.get("decisions",[]))
    for i,q in enumerate(p["questions"]):
        files=attachments.get(str(i),[])
        require(isinstance(files,list) and len(files)<=3 and len(images)+len(files)<=6,"每题最多 3 张，每轮最多 6 张图片")
        reply=dict(q,answer=text(a[str(i)],2000,bool(files)))
        if files:
            reply["images"]=[]
            for encoded in files:
                seq+=1
                images[seq]=read_image(encoded)
                reply["images"].append(seq)
            if not reply["answer"]:reply["answer"]="见答复图片"
        replies.append(reply)
    p.setdefault("decisions",[]).extend(replies)
    p["questions"]=[]
    p["status"]="planning"
    p["nodes"][0].update(state="pending",started=None,finished=None,error="")
    return images

def record(p,role,source,problem,suggestion=""):
    # Only a human-written rule is eligible for future prompts. Raw diagnostics stay in their project.
    p.setdefault("incidents",[]).insert(0,dict(id=uuid.uuid4().hex,time=int(time.time()*1000),role=role,
        source=source,problem=problem[:1200],suggestion=suggestion[:800],rule=""))

def lesson_sources(jobs,p,role):
    def compatible(other,owner):
        current=domains.modules_for(p)
        previous=domains.modules_for(other)
        kinds={k for k,t in domains.TYPES.items() if owner in t["roles"]}
        return any((not kinds or a["kind"] in kinds) and a["family"]==b["family"] and a["family"]!="other" and
                   a.get("route","")==b.get("route","") and a.get("model","").casefold()==b.get("model","").casefold()
                   and a.get("tool","").casefold()==b.get("tool","").casefold() and p.get("client","")==other.get("client","") for a in current for b in previous)
    rules=[]
    for other in jobs:
        for entry in other.get("incidents",[]):
            if not entry["rule"] or role not in ("lead","review",entry["role"]):continue
            if other["id"]!=p["id"] and (entry.get("scope")=="project" or not compatible(other,entry["role"])):continue
            rules.append(dict(time=entry["time"],role=entry["role"],rule=entry["rule"],origin=other["id"],
                              title=other.get("title",""),scope=entry.get("scope","related")))
    matches={}
    for row in sorted(rules,key=lambda r:-r["time"]):
        matches.setdefault((row["role"],row["rule"]),row)
        if len(matches)==8:break
    return list(matches.values())

def lessons(jobs,p,role):
    return [dict(role=r["role"],rule=r["rule"]) for r in lesson_sources(jobs,p,role)]

BUILTINS={
    "delivery":dict(name="工程交付报告",body="# {{项目名称}}\n\n{{项目目标}}\n\n## 实现路线\n{{实现路线}}\n\n## 需求确认\n{{需求确认}}\n\n## 接口约定\n{{接口约定}}\n\n## 验收要求\n{{验收要求}}\n\n## 分工与交付\n{{交付清单}}\n\n## 独立审查\n{{审查结果}}"),
    "spec":dict(name="产品需求规格书",body="# {{项目名称}} · 产品需求规格书\n\n## 产品目标与边界\n{{项目目标}}\n\n## 已确认需求\n{{需求确认}}\n\n## 模块与技术方案\n{{实现路线}}\n\n## 外部接口与约束\n{{接口约定}}\n\n## 验收标准\n{{验收要求}}\n\n## 待复核事项\n{{审查结果}}"),
    "test":dict(name="验证与测试报告",body="# {{项目名称}} · 验证与测试报告\n\n以下记录来自岗位交付与静态审查。实际测试结果须附环境、日期及原始证据。\n\n## 被测模块\n{{实现路线}}\n\n## 判定标准\n{{验收要求}}\n\n## 各岗位验证记录\n{{验证记录}}\n\n## 审查与待实测项\n{{审查结果}}"),
    "architecture":dict(name="架构设计说明",body="# {{项目名称}} · 架构设计说明\n\n## 设计目标\n{{项目目标}}\n\n## 关键决策\n{{需求确认}}\n\n## 模块划分与路线\n{{实现路线}}\n\n## 接口契约\n{{接口约定}}\n\n## 实现与风险\n{{交付清单}}\n\n## 集成验收\n{{验收要求}}"),
}
# Catalog owns the paths. Neither templates nor model output can choose a destination.
DOCUMENTS={}
def _doc(key,group,path,name,purpose,brief,sections=""):
    DOCUMENTS[key]=dict(name=name,group=group,path=path,purpose=purpose,brief=brief)
    if sections:
        body="# {{项目名称}}"+("" if key=="readme" else " · "+name)
        for label,field in sections:
            body+="\n\n## "+label+"\n\n{{"+field+"}}"
        BUILTINS[key]=dict(name=name,body=body)

_doc("readme","项目交接","README.md","README","快速了解项目、运行入口和文件位置","项目目标 使用步骤 文件索引",
     [("项目简介","项目目标"),("准备环境","部署步骤"),("快速开始","使用步骤"),("工程文件","文件索引"),("配套文档","文档索引")])
_doc("overview","项目交接","docs/PROJECT.md","项目说明书","说明目标、范围、模块职责和交付边界","项目目标 模块职责 验收要求",
     [("目标与范围","项目目标"),("已确认的需求","需求确认"),("模块与负责人","模块职责"),("技术路线","实现路线"),("交付标准","验收要求")])
_doc("manual","项目交接","docs/USER_GUIDE.md","使用说明书","面向操作者的准备、操作和异常处理","使用步骤 故障排查",
     [("适用范围","项目目标"),("使用前准备","部署步骤"),("操作步骤与预期现象","使用步骤"),("常见问题","故障排查"),("注意事项","风险清单")])
_doc("delivery","项目交接","REPORT.md","工程交付报告","汇总分工、交付物与独立审查结论","文件索引 审查结果")
_doc("spec","需求与设计","docs/REQUIREMENTS.md","产品需求规格书","记录已确认的需求、约束和验收标准","项目目标 需求确认 验收要求")
_doc("architecture","需求与设计","docs/ARCHITECTURE.md","架构设计说明","描述系统分层、技术路线和关键决策","实现路线 接口约定")
_doc("interfaces","需求与设计","docs/INTERFACES.md","接口与通信协议","约定数据格式、时序、单位和异常处理","接口约定 接口细节",
     [("系统约定","接口约定"),("信号、消息与边界条件","接口细节"),("模块归属","模块职责"),("接口验证","验证记录")])
_doc("trace","需求与设计","docs/TRACEABILITY.md","需求追踪表","按任务关联需求、文件、检查项和证据","追踪矩阵",
     [("需求基线","需求确认"),("任务与证据对照","追踪矩阵"),("覆盖范围与缺口","覆盖分析")])
_doc("build","开发与集成","docs/BUILD.md","构建与部署指南","准备环境，构建、安装、烧录或回退","实现路线 部署步骤",
     [("工具与目标平台","实现路线"),("构建、部署与回退","部署步骤"),("文件位置","文件索引"),("检查方法","检查清单")])
_doc("materials","开发与集成","docs/MATERIALS.md","物料与选型说明","归纳已提供的 BOM、关键器件和待定规格","物料说明 文件索引",
     [("目标模块","实现路线"),("物料来源与待核对项","物料说明"),("关联文件","文件索引"),("选型风险","风险清单")])
_doc("assembly","开发与集成","docs/ASSEMBLY.md","装配与接线指南","交代装配顺序、连接关系和上电前检查","装配步骤 接口约定",
     [("模块与型号","实现路线"),("接线依据","接口约定"),("装配与检查","装配步骤"),("安全注意事项","风险清单")])
_doc("integration","开发与集成","docs/INTEGRATION.md","联调与调试指南","逐步接入模块并确认接口与观测结果","联调步骤 检查清单",
     [("集成顺序","模块职责"),("接口约定","接口约定"),("联调步骤与观测点","联调步骤"),("故障定位","故障排查")])
_doc("test_plan","验证与验收","docs/TEST_PLAN.md","测试计划与用例","列出测试环境、输入、预期与判定条件","测试用例 检查清单",
     [("被测范围","模块职责"),("通过条件","验收要求"),("计划用例","测试用例"),("检查清单","检查清单")])
_doc("test","验证与验收","docs/TEST_REPORT.md","验证与测试报告","区分已有验证证据与待实测内容","验证记录 审查结果")
_doc("acceptance","验证与验收","docs/ACCEPTANCE.md","验收检查表","供交付双方逐项核对，结果由人填写","验收要求 检查清单",
     [("判定标准","验收要求"),("待核对事项","检查清单"),("独立审查","审查结果")])
_doc("risks","验证与验收","docs/RISKS.md","风险与问题清单","列出已知风险、审查问题和待验证项","风险清单 审查结果",
     [("模块风险","风险清单"),("阻塞问题与待验证项","审查结果")])
_doc("release","发布与维护","docs/RELEASE_NOTES.md","版本发布说明","记录本轮交付、调整范围与已知限制","交付摘要 范围变更 风险清单",
     [("本轮交付","交付摘要"),("范围调整","范围变更"),("已知限制","风险清单"),("审查状态","审查结果")])
_doc("maintenance","发布与维护","docs/MAINTENANCE.md","运行维护手册","交代日常巡检、日志、备份与恢复","维护步骤 故障排查",
     [("运行环境","实现路线"),("巡检、备份与恢复","维护步骤"),("排查方法","故障排查"),("维护边界","风险清单")])
_doc("troubleshooting","发布与维护","docs/TROUBLESHOOTING.md","故障排查手册","按症状给出定位步骤和恢复建议","故障排查 风险清单",
     [("症状与排查步骤","故障排查"),("关联接口","接口约定"),("已知风险","风险清单")])
BUILTINS["compact"]=dict(name="精简版",body="# {{项目名称}} · {{文档名称}}\n\n{{文档要点}}")
PRESETS={"基础交接":"readme overview manual delivery",
         "软件发布":"readme manual delivery spec architecture interfaces build test release maintenance",
         "硬件联调":"readme overview manual delivery interfaces materials assembly integration test_plan test risks",
         "验收归档":"readme overview manual delivery spec architecture interfaces trace test_plan test acceptance risks release"}
PRESETS={name:value.split() for name,value in PRESETS.items()}
GUIDANCE={
    "部署步骤":"列明依赖、工具、入口文件、构建部署和回退。命令必须有文件依据，硬件烧录需人工确认。",
    "使用步骤":"面向用户按顺序写准备、启动、典型操作、输入示例、预期现象、停止方式，引用本轮真实文件。",
    "故障排查":"按可能症状、检查点、恢复步骤撰写，区分推测与已知问题。",
    "接口细节":"按接口整理方向、信号或数据格式、单位、约束、错误响应，与源码核对。",
    "覆盖分析":"把已确认需求逐项映射至任务编号、交付路径和验证方法，指出未覆盖需求。",
    "物料说明":"依据交付清单或 BOM 摘录器件、规格与数量，引用来源，缺失项标注待核对。",
    "装配步骤":"仅按已知装配、接线、极性和供电约定列出顺序及断电检查项，条件未知时禁止建议上电。",
    "联调步骤":"按依赖顺序给出模块接入、输入、观测点、预期反应和停止条件。",
    "测试用例":"按编号给出前置条件、输入、步骤、预期结果及通过标准，覆盖异常边界。勿填写执行结论。",
    "维护步骤":"根据项目提供巡检、日志、备份、恢复与回退的操作建议。",
}
FIELDS="项目名称 项目目标 实现路线 需求确认 接口约定 验收要求 交付清单 审查结果 文档名称 文档要点 交付摘要 文件索引 文档索引 模块职责 检查清单 追踪矩阵 验证记录 风险清单 范围变更".split()+list(GUIDANCE)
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

def selected(p):
    if "documents" in p:return p["documents"]
    return {"delivery":p.get("template") or BUILTINS["delivery"]}

def freeze(choices,library,source=None):
    require(isinstance(choices,dict) and set(choices)<=set(DOCUMENTS),"请选择清单内的交付文档")
    saved=selected(source) if source else {}
    docs={}
    for kind in DOCUMENTS:
        if kind not in choices:continue
        key=choices[kind]
        require(isinstance(key,str),"文档模板编号无效")
        layout=saved.get(kind) if key=="@saved" else library.get(key)
        require(layout,"文档模板已变更，请重新选择")
        docs[kind]=template(layout["name"],layout["body"])
    return docs

def guidance(p):
    fields=set()
    for kind,layout in selected(p).items():
        slots=SLOT.findall(layout["body"])
        fields.update(slots)
        if "文档要点" in slots:fields.update(DOCUMENTS[kind]["brief"].split())
    return {k:v for k,v in GUIDANCE.items() if k in fields}

def fields_for(p):
    from team import ROLES
    items,summary,files,roles,checks,matrix,verification,risks=([] for _ in range(8))
    def cell(value):return value.replace("|",r"\|").replace("\r","").replace("\n","<br>")
    matrix.extend(["| 任务 | 实现范围 | 文件 | 判定条件 | 验证记录 |","| --- | --- | --- | --- | --- |"])
    for n in p["nodes"][1:-1]:
        r=n["result"]
        title=n["id"]+" · "+n["title"]
        owner=ROLES[n["role"]][0]
        items.extend(["### "+n["title"]+" · "+owner,r["summary"]])
        if n.get("used_skills"):items.append("岗位技能　"+"、".join(n["used_skills"]))
        items.extend([", ".join(n["paths"]),r["verification"],r["risks"]])
        summary.append("- **"+title+"**　"+r["summary"])
        files.extend(f"- `{path}`　{title}" for path in n["paths"])
        roles.append("- **"+title+"**　"+owner+"　"+n["brief"]+"（前置 "+", ".join(n["depends"])+"）")
        checks.append("- [ ] "+title+"　"+n["check"])
        verification.append("### "+title+"\n\n"+r["verification"])
        if r["risks"]:risks.append("- "+title+"　"+r["risks"])
        matrix.append("| "+" | ".join(map(cell,[title,n["brief"],", ".join(n["paths"]),n["check"],r["verification"]]))+" |")
    r=p["nodes"][-1]["result"]
    audit=[r["summary"],"静态审查通过" if r["passed"] else "草稿，需修改"]
    audit.extend(i["task"]+" "+i["reason"]+" "+i["fix"] for i in r["issues"])
    audit.extend(p.get("validation",{}).get("checks",[]))
    if p.get("hold"):audit.append("草稿 · "+p["hold"]["message"])
    if p.get("build"):audit.append(p["build"]["source"])
    audit.append("仍需验证\n"+r["pending"])
    choices="\n\n".join(q["question"]+"\n\n"+q["answer"]+(f"（{len(q['images'])} 张图片仅保存在本机项目内）" if q.get("images") else "") for q in p.get("decisions",[]))
    routes="\n".join("- "+" · ".join(x for x in m.values() if x) for m in domains.describe(p))
    fields={"项目名称":p["title"],"项目目标":p["goal"],"实现路线":routes,"需求确认":choices or "未单独追问",
            "接口约定":p["contract"],"验收要求":p["acceptance"],"交付清单":"\n\n".join(filter(None,items)),
            "审查结果":"\n\n".join(audit),"交付摘要":"\n".join(summary),
            "文件索引":"以下路径相对于交付目录。使用 ZIP 时，请从 `deliverables/` 目录查找。\n\n"+"\n".join(files),
            "模块职责":"\n".join(roles),"检查清单":"\n".join(checks),"追踪矩阵":"\n".join(matrix),
            "验证记录":"\n\n".join(verification),"风险清单":"\n".join(risks) or "各岗位未单列风险，仍需按实际环境复核。",
            "范围变更":"本轮移除　"+"、".join(p["removed_scope"]) if p.get("removed_scope") else "未记录移除的任务。"}
    for k in GUIDANCE:
        fields[k]=r.get("documentation",{}).get(k) or "待补充。本轮未提供“"+k+"”的依据，请由项目负责人核实。"
    return fields

def render(p,kind,layout,fields):
    info=DOCUMENTS[kind]
    fields=dict(fields)
    fields["文档名称"]=info["name"]
    fields["文档索引"]="\n".join("- "+DOCUMENTS[k]["name"]+"　"+DOCUMENTS[k]["path"] for k in selected(p) if k!=kind) or "本轮未选择其他文档。"
    fields["文档要点"]="\n\n".join("## "+s+"\n\n"+fields[s] for s in info["brief"].split())
    body=layout["body"]
    # Resolve placeholders once. Generated text must not introduce new placeholders.
    require(len(body)+sum(len(fields[key]) for key in SLOT.findall(body))<=600000,"文档过长，请减少模板中重复的占位符")
    result=SLOT.sub(lambda m:fields[m[1]],body)
    if kind=="delivery":
        if "{{审查结果}}" not in body and "{{文档要点}}" not in body:result+="\n\n## 独立审查\n"+fields["审查结果"]
        if p.get("removed_scope") and "{{范围变更}}" not in body:result+="\n\n## 本轮移除的任务\n"+"、".join(p["removed_scope"])
    if kind=="acceptance":result+="\n\n## 人工确认\n\n验收结论 __________　签字 __________　日期 __________"
    if not p["nodes"][-1]["result"]["passed"]:result="> 草稿 · 审查未通过，需修改后复核。\n\n"+result
    import quality
    if quality.gowin(p):
        state=quality.inspect(p)
        detail="、".join(state["missing"])
        result="> "+("草稿 · " if not state["can_accept"] else "")+state["target"]+" · "+state["summary"]+(" · 待补 "+detail if detail else "")+" · 未验证实机\n\n"+result
    elif (p.get("required_checks") or p.get("requirements") or p.get("delivery_strict")) and not quality.inspect(p)["can_accept"]:
        result="> 草稿 · 本轮交付检查尚未全部通过。\n\n"+result
    return result.rstrip()+"\n"

def outputs(p):
    layouts=selected(p)
    if not layouts:return {}
    fields=fields_for(p)
    return {DOCUMENTS[k]["path"]:render(p,k,v,fields) for k,v in layouts.items()}

def report(p):
    docs=outputs(p)
    require("REPORT.md" in docs,"本轮未选择工程交付报告")
    return docs["REPORT.md"]
