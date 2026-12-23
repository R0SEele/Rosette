"""Typed requirements, immutable black-box examples and cross-discipline interface checks."""
import csv
import io
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath

from team import require, safe_path, text

METHODS = {"files":"交付清单","runtime":"运行测试","tool":"工程工具","interface":"接口比对",
           "manual":"人工复核","device":"实物验证"}
KINDS = ("functional","interface","performance","safety","delivery","compliance")
UNITS = {}
for dimension, factors in {
    "time":{"s":"1","ms":".001","us":".000001","ns":".000000001","min":"60"},
    "frequency":{"hz":"1","khz":"1000","mhz":"1000000","ghz":"1000000000"},
    "length":{"m":"1","cm":".01","mm":".001","um":".000001","in":".0254"},
    "voltage":{"v":"1","mv":".001","uv":".000001"},
    "current":{"a":"1","ma":".001","ua":".000001"},
    "resistance":{"ohm":"1","kohm":"1000","mohm":"1000000"},
    "rate":{"baud":"1","bps":"1","kbps":"1000","mbps":"1000000"},
}.items():
    for symbol,scale in factors.items():UNITS[symbol]=(dimension,Decimal(scale))

def _workers(tasks):
    return {n["id"]:n for n in tasks if n.get("id") and n.get("paths") and n.get("role") not in ("review","lead")}

def normalize(items, tasks=(), *, strict=False, requests=False):
    require(isinstance(items,list) and len(items)<=120,"需求验收表最多 120 项")
    owners=_workers(tasks)
    result=[]
    for i,item in enumerate(items,1):
        require(isinstance(item,dict),"需求验收项格式无效")
        key=item.get("id") or f"R{i}"
        require(isinstance(key,str) and re.fullmatch(r"R[1-9][0-9]{0,2}",key),"需求编号须为 R1、R2 等")
        require(key not in {r["id"] for r in result},"需求编号重复")
        severity=item.get("severity","must")
        kind=item.get("kind","functional")
        require(severity in ("must","should") and kind in KINDS,"需求级别或类型无效")
        method=item.get("method") or ("files" if kind=="delivery" else "manual")
        require(method in METHODS and (method!="files" or kind=="delivery"),"功能、性能或安全要求须有独立证据")
        require(kind!="safety" or method in ("manual","device","runtime"),"安全要求须有明确测试或人工实测")
        evidence=item.get("evidence",[])
        require(isinstance(evidence,list) and len(evidence)<=24,"每项需求最多 24 个证据路径")
        paths=list(dict.fromkeys(safe_path(p) for p in evidence))
        owner=text(item.get("owner",""),20,True)
        if not requests:
            require(owner in owners and paths and set(paths)<=set(owners[owner]["paths"]),
                    f"{key} 需要专业负责人及归其所有的实际文件")
        result.append(dict(id=key,title=text(item.get("title",""),180),kind=kind,severity=severity,
                           acceptance=text(item.get("acceptance",""),1200),owner=owner,evidence=paths,method=method))
    if strict:require(any(x["severity"]=="must" for x in result),"请至少为一项必测需求指定负责人和预期")
    return result

def cases(items,tasks,requirements):
    require(isinstance(items,list) and len(items)<=96,"运行用例最多 96 项")
    refs={r["id"]:r for r in requirements if r["method"]=="runtime"}
    result=[]
    for item in items:
        require(isinstance(item,dict) and item.get("requirement") in refs,"运行用例必须关联 runtime 需求")
        key=item["requirement"]
        path=safe_path(item["entry"])
        require(path in refs[key]["evidence"] and path.lower().endswith((".py",".js",".mjs",".cjs",".c",".cpp",".cs")),
                "运行入口必须属于该需求，使用 Python、Node、C/C++ 或 C# 单一入口")
        require(type(item["exit"]) is int and 0<=item["exit"]<=125,"退出码须为 0 到 125")
        for field in ("stdin","expected"):
            require(isinstance(item[field],str) and len(item[field])<=8000 and "\0" not in item[field],"运行输入输出须为 8000 字以内的文本")
        require(item["expected"].strip() or item["exit"]!=0,"成功用例应核对实际输出")
        row=dict(requirement=key,entry=path,stdin=item["stdin"],expected=item["expected"],exit=item["exit"])
        require(not any((r["entry"],r["stdin"])==(path,row["stdin"]) and
                        (r["expected"],r["exit"])!=(row["expected"],row["exit"]) for r in result),"同样输入的预期结果冲突")
        if row not in result:result.append(row)
    for key in refs:
        tests=[r for r in result if r["requirement"]==key]
        require(len({r["stdin"] for r in tests})>=2 and len({(r["expected"],r["exit"]) for r in tests})>=2 and
                any(r["exit"]==0 for r in tests),f"{key} 请提供至少两个输入和预期均不同的测试，覆盖正常与异常或边界")
    require(sum(len(r["stdin"])+len(r["expected"]) for r in result)<=100000,"运行用例合计最多 10 万字符")
    return result

def interfaces(rows,tasks):
    require(isinstance(rows,list) and len(rows)<=160,"接口契约最多 160 项")
    owners=_workers(tasks)
    result=[]
    for item in rows:
        require(isinstance(item,dict),"接口格式无效")
        key=text(item["id"],40)
        require(re.fullmatch(r"I[1-9]\d{0,3}",key) and all(key!=r["id"] for r in result),"接口编号重复或格式错误")
        a,b=text(item["producer"],20),text(item["consumer"],20)
        require(a in owners and b in owners and a!=b and a in owners[b]["depends"],f"{key} 消费者须直接依赖接口提供者")
        sources=item["source"]
        require(isinstance(sources,list) and len(sources)==2 and
                all(safe_path(path) in owners[owner]["paths"] for owner,path in zip((a,b),sources)),
                f"{key} 依据须依次列出双方各一个实际文件")
        result.append(dict(id=key,name=text(item["name"],120),producer=a,consumer=b,
                           value=text(item["value"],160),unit=text(item["unit"],32,True),source=list(sources)))
    return result

def quantity(value,unit=""):
    raw=str(value).strip().strip("\"'")
    match=re.fullmatch(r"([+-]?(?:\d{1,16}(?:\.\d{1,16})?|\.\d{1,16})(?:[Ee][+-]?\d{1,2})?)\s*([a-zA-ZµμΩ°%]*)",raw)
    if not match:return ("literal",raw,unit.strip())
    symbol=(match[2] or unit).replace("µ","u").replace("μ","u").replace("Ω","ohm")
    # Lowercase mΩ means milliohms. Uppercase MΩ means megaohms.
    if symbol in ("mohm","mOhm","mOHM"):return ("resistance",Decimal(match[1])*Decimal(".001"))
    dim,scale=UNITS.get(symbol.lower(),(symbol,Decimal(1)))
    return dim,Decimal(match[1])*scale

def locate(path,body,name):
    """Read named data fields, never match unrelated numbers or text in comments."""
    if not isinstance(body,str) or not body:return []
    ext=PurePosixPath(path).suffix.lower()
    found=[]
    def add(number,value,unit=""):
        val=str(value).strip().strip("\"'").rstrip(";")
        if val:found.append(dict(line=number,value=val[:160],unit=unit[:32]))
    if ext==".json":
        try:obj=json.loads(body)
        except (ValueError,RecursionError):return []
        def field(obj):
            if isinstance(obj,list):
                for v in obj:field(v)
            elif isinstance(obj,dict):
                for k,v in obj.items():
                    if k==name:
                        if isinstance(v,dict) and "value" in v:add(0,v["value"],str(v.get("unit","")))
                        elif isinstance(v,(str,int,float)):add(0,v)
                    else:field(v)
                if obj.get("name")==name and "value" in obj:add(0,obj["value"],str(obj.get("unit","")))
        field(obj)
        return found
    if ext in (".csv",".tsv"):
        try:
            grid=csv.reader(io.StringIO(body),delimiter="\t" if ext==".tsv" else ",")
            for i,cells in enumerate(grid,1):
                if len(cells)>=2 and cells[0].strip()==name:add(i,cells[1],cells[2].strip() if len(cells)>2 else "")
        except csv.Error:return []
        return found
    key=re.escape(name)
    patterns=[rf'(?:^|\s)(?:#\s*define\s+{key}\s+|{key}\s*(?:=|:)\s*)["\x27]?([A-Za-z_0-9.+µμΩ-]+)(?:\s+([a-zA-ZµμΩ]+))?',
              rf'^\s*IO_LOC\s+"{key}"\s+(\w+)',
              rf'^\s*set_property\s+PACKAGE_PIN\s+(\w+)\s+\[get_ports\s+\{{?{key}\}}?\]',
              rf'^\s*set_location_assignment\s+(?:PIN_)?(\w+)\s+-to\s+{key}\b',
              rf'^\s*(\w+)\.Signal\s*=\s*{key}\s*$',
              rf'^\s*\.param\s+{key}\s*=\s*(\S+)',
              rf'^\s*\(net\s+\(code\s+\d+\)\s+\(name\s+"?{key}"?\)\s+\(node\s+\(ref\s+([^\)]+)\)']
    compiled=[re.compile(x) for x in patterns]
    body=re.sub(r"/\*.*?\*/",lambda m:"\n"*m[0].count("\n"),body,flags=re.S)
    for i,line in enumerate(body.splitlines(),1):
        line=line.split("//",1)[0]
        if not line.lstrip().startswith("#define"):line=line.split("#",1)[0]
        if name not in line:continue
        for pattern in compiled:
            if m:=pattern.search(line):
                val=m[1]
                if ext in (".c",".h",".cpp") and re.fullmatch(r"\d+[uUlL]+",val):val=val.rstrip("uUlL")
                add(i,val,(m[2] or "") if m.lastindex==2 else "")
                break
    return found

def compare(p,files):
    results=[]
    for row in p.get("interfaces",[]):
        want=quantity(row["value"],row["unit"])
        sides=[]
        for task,path in zip((row["producer"],row["consumer"]),row["source"]):
            values=locate(path,files.get(path),row["name"])
            # Numeric constants without explicit units are only eligible when the
            # key carries a unit or the contract uses a dimensionless number.
            for v in values:
                if not v["unit"] and row["unit"] and row["name"].lower().endswith("_"+row["unit"].lower()):v["unit"]=row["unit"]
                v["ok"]=quantity(v["value"],v["unit"])==want
            ok=bool(values) and all(v["ok"] for v in values)
            sides.append(dict(task=task,path=path,ok=ok,values=values[:8],
                              detail="、".join(f"第 {v['line']} 行 {v['value']} {v['unit']}".replace("第 0 行 ","") for v in values[:4]) or "未读到命名字段"))
        results.append(dict(**row,sides=sides,ok=all(s["ok"] for s in sides)))
    return results

def inspect_interfaces(p,files,proof):
    proof["interfaces"]=compare(p,files)
    for row in proof["interfaces"]:
        a,b=row["sides"]
        for side in (a,b):
            if side["ok"]:continue
            proof["issues"].append(dict(task=side["task"],category="interface",
                reason=f"{row['id']} {row['name']} 约定 {row['value']} {row['unit']}，{a['path']} {a['detail']}，{b['path']} {b['detail']}",
                fix="核对本人配置与上游，使用同名字段和可核对的单位。不得更改既定预期或仅添加注释。"))
    if proof["interfaces"]:proof["checks"].append("接口核对 · %d/%d"%(sum(i["ok"] for i in proof["interfaces"]),len(proof["interfaces"])))

def evaluate(project,files,review=None,revision=None):
    import quality
    items=project.get("requirements",[])
    proof=project.get("validation",{})
    if revision is None:revision=quality.fingerprint(project) if items else ""
    if proof.get("revision")!=revision:proof={}
    problems={x.get("task") for x in (review or {}).get("issues",[])}
    by_id=_workers(project.get("nodes",[]))
    rows=[]
    for req in items:
        owner=req.get("owner","")
        task=by_id.get(owner,{})
        paths=req.get("evidence",[])
        present=[k for k in paths if k in task.get("paths",[]) and isinstance(files.get(k),str) and files[k].strip()]
        covered=bool(paths and len(present)==len(paths) and task.get("state")=="done")
        method=req.get("method","manual")
        actual=""
        verified=False
        if method=="files" and req["kind"]=="delivery":
            verified=bool(proof and (review or {}).get("passed") is True and not problems)
            if verified:actual="清单与本轮文件一致，静态审查通过"
        elif method=="interface":
            refs=[r for r in proof.get("interfaces",[]) if owner in (r["producer"],r["consumer"]) and set(paths)&set(r["source"])]
            verified=bool(refs and all(r["ok"] for r in refs))
            actual="、".join(r["id"]+(" 一致" if r["ok"] else " 冲突") for r in refs)
        elif method=="runtime":
            tests=[t for t in proof.get("runtime",[]) if t["requirement"]==req["id"]]
            wanted=[t for t in project.get("cases",[]) if t["requirement"]==req["id"]]
            verified=bool(len(wanted)>=2 and [t["case"] for t in tests]==wanted and all(t["passed"] for t in tests))
            actual=" · ".join(str(t["stdout"])[:90]+f" (退出 {t['code']})" for t in tests)[:600]
        elif method=="tool":
            # A tooling receipt is only eligible for its specific measured input.
            tests=[t for t in proof.get("measurements",[]) if t["requirement"]==req["id"] and t["path"] in paths]
            expected=[path for path,test in project.get("required_checks",{}).get("multi",{}).items() if test.get("requirement")==req["id"]]
            verified=bool(expected and [t["path"] for t in tests]==expected and all(t["passed"] for t in tests))
            actual="、".join(t["actual"][:180] for t in tests)
        if method in ("manual","device","tool"):
            record=project.get("observations",{}).get(req["id"],{})
            if record.get("revision")==revision and record.get("method")==method:
                verified=record["passed"] is True
                actual=record["actual"]+" · "+record["file"]+" · "+record["source"]
        status=("blocked" if owner in problems else "verified" if covered and verified else "covered" if covered else "pending")
        rows.append(dict(req,status=status,present=present,missing=[k for k in paths if k not in present],
                         actual=actual,revision=revision if covered else "",method_label=METHODS[method]))
    missing=sum(r["severity"]=="must" and r["status"]!="verified" for r in rows)
    verified=sum(r["status"]=="verified" for r in rows)
    strict=bool(project.get("requirements_strict",bool(rows)))
    return dict(strict=strict,total=len(rows),verified=verified,blocked=sum(r["status"]=="blocked" for r in rows),
                missing=missing,items=rows,can_accept=not missing and (bool(rows) or not strict),
                summary=f"需求 {verified}/{len(rows)} 项已验证"+(f" · {missing} 项必测未通过" if missing else "") if rows else "未设置需求验收表")
