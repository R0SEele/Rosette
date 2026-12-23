using Microsoft.Win32;
using System.Text.Json;

namespace Rosette;

public partial class Shell {
    bool CanEditPlan=>workers.Any()&&!IsRunning&&project.S("status")!="done";
    static string ShortDigest(string digest)=>digest.Length>12?digest[..12]:digest;
    static string ResultLabel(string status)=>status switch {
        "verified"=>"已验证","covered"=>"已交文件","blocked"=>"需修改","pending"=>"待提交",
        "found"=>"已发现","missing"=>"缺少组件",_=>"待核对"};
    void SaveChange(string op,object payload,string message="")=>Run(async()=>{
        var reply=await engine.Call(op,payload);
        Dismiss();await Refresh();
        Notice(message!=""?message:reply.S("message")!=""?reply.S("message"):"项目已更新。");
    });
    FrameworkElement ProductStatus(){
        var q=project["quality"];
        var stages=Wrap();
        foreach(var row in q.A("stages")){
            string s=row.S("status");
            var color=s is "通过" or "人工实测"?Green:s=="未要求"?Muted:Ink;
            var stage=V(Txt(row.S("label"),12,Muted),Txt(s,15,color,true).Gap(0,4));
            stages.Put(stage.Wide(105).Gap(0,0,5,7));
        }
        var missing=q.Keys("missing");
        var msg=project.S("status") switch{
            "approval"=>"待确认分工和验收范围","clarifying"=>"等待补充产品信息","planning"=>"正在拆解需求",
            "paused" when project.B("budget_hold")=>"已达到项目 Token 预算",
            "done" when q.B("can_accept")=>"本轮已验收",
            _ when q.B("can_accept")=>"可交付 · 等待你验收",
            _ when missing.Length>0&&project.S("status") is "changes" or "ready"=>"待补齐 "+missing.Length+" 项",
            _=>State(DisplayStage(project))
        };
        var box=V(Row(null,Txt(msg,18,q.B("can_accept")?Green:Ink,true,true),
            page=="acceptance"?Btn("交付文件",()=>Go("files"),"files","bare"):Btn("工程验收",()=>Go("acceptance"),"shield-check","rose")),
            Rule().Gap(0,10,0,12),stages);
        if(project.S("status") is "ready" or "changes" or "done"&&missing.Length>0)
            box.Put(Txt("尚缺  "+Join(missing.Take(4))+(missing.Length>4?" 等":""),14,Wine,true,true).Gap(0,6));
        if(project["hold"].S("message")!="")box.Put(Desc(project["hold"].S("message")));
        return Box(box,Paper,16,11,Line).Gap(0,0,0,14);
    }
    FrameworkElement AcceptancePage(){
        var q=project["quality"];
        var ready=project.S("status")=="ready";
        var actions=Wrap(Btn("版本记录",Versions,"history"),Btn("用量与权限",Budget,"settings-2").Gap(8));
        var pageBody=V(PageHead("工程验收",project.S("title")+"   /   "+ShortDigest(q.S("revision")),actions),ProductStatus());
        var tools=Wrap();
        if(CanEditPlan){
            tools.Put(Btn("增补任务",AddAssignment,"plus","bare"),Btn("调整依赖",EditDependencies,"git-fork","bare").Gap(6),
                      Btn("修改验收依据",EditCriteria,"pencil","bare").Gap(6));
        }
        if(project.S("status")=="approval")tools.Put(Btn("核对方案",()=>Run(async()=>ApprovalForm(await engine.Call("skills",new{id=pid}))),"check","primary").Gap(6));
        if(ready&&project.B("delivery_strict")&&!q.B("can_accept"))tools.Put(Btn("重新核验",ContinueRepair,"refresh-cw","rose").Gap(6));
        pageBody.Put(tools,Label("各模块交付目标"),Rule());
        foreach(var m in q.A("modules")){
            string owners=Join(m.Keys("owners"));
            var verified=m.B("verified");
            bool canAttach=ready&&!verified&&meta["output_groups"]?[m.S("target")]!=null;
            pageBody.Put(ListItem("layers-3",m.S("id")+"   "+m.S("name")+"   ·   "+m.S("label"),
                (owners!=""?owners+"   /   ":"")+m.S("detail"),
                H(verified?Ui.Tag("已核对",true):null,canAttach?Btn("关联产物",()=>VendorEvidence(m),"folder-open"):
                    ready&&m.S("target")=="flash"&&!verified?Btn("核对位流",()=>AttachModuleBuild(m.S("id")),"folder-open"):null,
                    Btn("询问",()=>Discuss(project,"lead",m.S("name")+" "+m.S("detail")),"send","bare").Gap(4))));
        }
        if(project["intake"]!=null){
            var scope=project["intake"]["overview"];
            pageBody.Put(Label("接手基线"),Desc(scope.S("origin")+" · "+scope.S("total")+" 份文件   "+ShortDigest(scope.S("git"))),
                Mono(Join(scope.Keys("entries"))),Desc("导入时记录 "+scope.A("baseline").Count+" 项问题，可在版本记录中比较。"));
        }
        pageBody.Put(Label("需求与接口"),CriteriaView(true));
        if(project.A("cases").Count>0)pageBody.Put(Section("固定运行用例  ·  "+project.A("cases").Count,CasesView(),true).Gap(0,14));
        pageBody.Put(Section("开发环境",EnvironmentReport(project["environment"]),!project["environment"].B("ready")).Gap(0,16),
            Section("本轮检查记录",V(project["validation"].Keys("checks").Select(k=>Desc(k)).ToArray())).Gap(0,14));
        if(q.A("issues").Count>0){
            pageBody.Put(Label("待处理的问题"),Rule());
            foreach(var issue in q.A("issues")){
                var t=workers.FirstOrDefault(n=>n.S("id")==issue.S("task"));
                pageBody.Put(ListItem("activity",issue.S("task")+"   "+issue.S("reason"),issue.S("fix"),
                    t==null?null:Btn("询问负责人",()=>Discuss(project,t.S("role"),issue.S("reason")),"send","bare")));
            }
        }
        pageBody.Put(AdvancedActions());
        return pageBody;
    }
    FrameworkElement EnvironmentReport(JsonNode report){
        var box=V(Desc(report.S("summary")));
        foreach(var row in report.A("checks")){
            var status=row.S("status");
            box.Put(Row(null,V(Txt(row.S("label")+(row.B("required")?"   ·   必需":"   ·   推荐"),14,Ink,true,true),
                Desc(row.S("detail")+(row.S("fix")==""?"":"\n"+row.S("fix")))),
                status=="found"?Txt("已发现",13,Muted):Ui.Tag(ResultLabel(status),status=="verified")).Gap(0,7));
        }
        return box;
    }
    FrameworkElement CasesView(){
        var box=V();
        var results=project["validation"].A("runtime");
        foreach(var test in project.A("cases")){
            var actual=results.FirstOrDefault(r=>JsonNode.DeepEquals(test,r["case"]));
            box.Put(Box(V(Row(null,Txt(test.S("requirement")+"   "+test.S("entry"),13,Ink,true,true),
                actual==null?Txt("待测",12,Muted):Ui.Tag(actual.B("passed")?"通过":"未通过",actual.B("passed"))),
                Mono("输入   "+Brief(test.S("stdin"),300)+"\n预期   "+Brief(test.S("expected"),300)+"    退出码 "+test.I("exit")).Gap(0,6),
                actual==null?null:Mono("实际   "+Brief(actual.S("stdout"),300)+"    退出码 "+actual.I("code"))),Paper,12,8,Line).Gap(0,7));
        }
        return box;
    }
    FrameworkElement CriteriaView(bool links){
        var rows=V();
        var data=project["quality"]?["requirements"];
        if(data.A("items").Count==0)rows.Put(Desc("本轮未设置逐项验收条件。可在工程验收页补充。"));
        foreach(var r in data.A("items")){
            string task=r.S("owner"),status=r.S("status");
            string label=task+"   ·   "+(r.S("severity")=="must"?"必测":"建议")+"   ·   "+r.S("method_label");
            var body=V(Txt(label,12,Muted).Gap(0,6),Desc("预期    "+r.S("acceptance")),
                r.S("actual")==""?null:Txt("实测    "+r.S("actual"),14,Ink,false,true),Mono(Join(r.Keys("evidence"))).Gap(0,4));
            if(links){
                var buttons=Wrap();
                var owner=workers.FirstOrDefault(t=>t.S("id")==task);
                if(owner!=null)buttons.Put(Btn("询问负责人",()=>Discuss(project,owner.S("role"),r.S("title")+" "+Join(r.Keys("evidence"))),"send","bare"));
                if(project.S("status")=="ready"&&r.S("method") is "manual" or "device" or "tool")
                    buttons.Put(Btn("录入实测",()=>Observation(r),"file-plus-2","rose"));
                body.Put(buttons.Gap(0,6));
            }
            rows.Put(Box(V(Row(null,Txt(r.S("id")+"   "+r.S("title"),14,Ink,true,true),
                Ui.Tag(ResultLabel(status),status=="verified")),body),Card,13,8,Line).Gap(0,7));
        }
        foreach(var r in project.A("interfaces")){
            var result=project["validation"].A("interfaces").FirstOrDefault(t=>t.S("id")==r.S("id"));
            var panel=V(Mono(Join(r.Keys("source"))));
            foreach(var s in result.A("sides"))
                panel.Put(Txt(s.S("task")+"  "+s.S("path")+"   "+s.S("detail"),13,s.B("ok")?Green:Wine,false,true).Gap(0,4));
            rows.Put(Box(V(Row(null,Txt(r.S("name")+"   "+r.S("value")+" "+r.S("unit")+"     "+r.S("producer")+" → "+r.S("consumer"),14,Ink,true,true),
                result==null?Txt("待核对",13,Muted):Ui.Tag(result.B("ok")?"一致":"有冲突",result.B("ok"))),panel.Gap(0,7)),Paper,12,8,Line).Gap(0,8));
        }
        return rows;
    }
    void Budget(){
        var data=project["usage_summary"];
        var amount=Input(project.S("token_budget"),1,9);
        var list=V();
        var top=V(Txt("已报告 "+data.S("used")+" Token",20,Ink,true),
            Desc("输入和输出相加，含缓存输入。0 表示不设上限。收到用量达到上限后暂停新任务，正在执行的请求仍可能超过。"),
            Label("项目上限"),amount,Label("最近 20 次请求"));
        foreach(var turn in project.A("turns").Reverse().Take(20)){
            list.Put(Row(null,Txt(turn.S("task")+"  "+Role(turn.S("role"))+"  "+turn.S("model"),13),
                Mono("输入 "+turn.S("input_tokens")+"    输出 "+turn.S("output_tokens"))).Gap(0,5));
        }
        top.Put(list,Label("操作范围"),Desc("工作默认在副本进行。发送给模型的内容包括目标、所选参考资料、上游交付和已启用的技能。"));
        foreach(var (key,item) in project.Map("permissions")){
            var until=DateTimeOffset.FromUnixTimeSeconds(item["expires"].GetValue<long>()).ToLocalTime();
            top.Put(Desc((key=="runtime"?"运行工程":key)+"    "+(until>DateTimeOffset.Now?"有效至 "+until.ToString("MM/dd HH:mm"):"已过期")));
        }
        bool edit=!IsRunning&&project.S("status")!="done";
        if(edit){
            if(project.A("cases").Count>0)top.Put(Btn("授权运行 1 小时",()=>Ask("确认运行可信工程？","以你的账户权限执行已列出的测试入口，含自动修复后的版本。临时目录无法隔离其他资源。","确认授权",
                ()=>SaveChange("action",new{id=pid,rev=revision,op="grant",operation="runtime",confirmed=true})),"play","rose"));
            top.Put(Btn("撤销全部授权",()=>SaveChange("action",new{id=pid,rev=revision,op="revoke"}),"x","bare").Gap(0,5));
        }
        top.Put(Section("授权记录",V(project.A("access_log").Reverse().Select(r=>Desc(r.S("action")+" · "+r.S("operation")+"   "+r.S("identity"))).ToArray())).Gap(0,14));
        amount.IsReadOnly=!edit;
        Dialog("项目用量与操作权限",top,edit?"保存预算":"",()=>{
            if(!int.TryParse(amount.Text.Trim()==""?"0":amount.Text,out int tokenBudget)||tokenBudget<0||tokenBudget>100000000){Notice("请输入有效的非负整数。");return;}
            SaveChange("action",new{id=pid,rev=revision,op="budget",token_budget=tokenBudget});
        },650);
    }
    void Observation(JsonNode r){
        var actual=Input("",3,800);var source=Input("",1,180);var doc=Input("",1,500,true);
        var ok=Check("我确认实测达到了上述预期");
        Dialog("关联实测记录",V(Txt(r.S("title"),16,Ink,true,true),Desc(r.S("acceptance")),
            Label("实测结果及单位"),actual,Label("设备型号、版本和记录人"),source,Label("本轮原始记录"),
            Row(null,doc,Btn("选择",()=>doc.Text=Open(dir:workspace)??doc.Text,"folder-open").Gap(7)),ok.Gap(0,14),
            Desc("选择工作区内的日志、CSV、截图或 PDF。未勾选通过时，记录保留并维持未通过状态。")),"保存记录",
            ()=>SaveChange("action",new{id=pid,rev=revision,op="evidence",revision=project["quality"].S("revision"),
                requirement=r.S("id"),actual=actual.Text,source=source.Text,path=doc.Text,passed=ok.IsChecked==true,confirmed=true}),625);
    }
    void VendorEvidence(JsonNode m){
        var tool=Input("",1,80);var version=Input("",1,80);var config=Input("",2,500);
        string[] paths=[];
        var names=V();
        var groups=meta["output_groups"].A(m.S("target")).Select(g=>string.Join(" / ",g.AsArray().Select(x=>x.S())));
        var confirm=Check("我已核对本轮源码、器件、参数和原厂报告");
        Dialog("关联本轮原厂产物",V(Txt(m.S("name")+"   ·   "+m.S("label"),16,Ink,true,true),
            Desc("每组至少一份文件，保存在当前工作区。关联后会标记为人工核对，验收时再次检查文件内容。"),
            Mono(string.Join("\n",groups)),Label("使用的软件与版本"),Row(null,tool,version.Wide(140).Gap(8)),Label("器件或运行环境及构建配置"),config,
            Btn("选择多个文件",()=>{
                var picker=new OpenFileDialog{Multiselect=true,InitialDirectory=workspace};
                if(picker.ShowDialog(this)!=true)return;
                paths=picker.FileNames;names.Children.Clear();
                foreach(var path in paths)names.Put(Mono(Path.GetFileName(path)));
            },"folder-open").Gap(0,10),names.Gap(0,8),confirm.Gap(0,12)),"关联并复核",()=>{
            if(confirm.IsChecked!=true){Notice("请先核对产物来源。");return;}
            SaveChange("action",new{id=pid,rev=revision,op="evidence",module=m.S("id"),paths,tool=tool.Text,version=version.Text,
                configuration=config.Text,revision=project["quality"].S("revision"),confirmed=true});
        },640);
    }
}
