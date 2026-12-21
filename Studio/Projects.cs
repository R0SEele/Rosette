using Microsoft.Win32;
using System.Text.Json;

namespace Rosette;

public partial class Shell {
    JsonArray nodes=>project.A("nodes");
    IEnumerable<JsonNode> workers=>nodes.Where(n=>n.A("paths").Count!=0);
    static string Join(IEnumerable<string> xs)=>string.Join("、",xs.Where(s=>!string.IsNullOrWhiteSpace(s)));
    void Act(string op,string task="",string note="",object notes=null,string[] affected=null,JsonNode item=null){
        var key=item==null?pid:item.S("id");
        var rev=item==null?revision:item.I("rev");
        Run(async()=>{
            try{await engine.Call("action",new{op,id=key,rev,task,note,notes,affected,confirmed=op=="purge"});}
            catch{Dismiss();await Refresh();throw;}
            Dismiss();ClearSkillEdits();
            if(op=="trash"&&key==pid){page="home";await Refresh(true,"");}
            else if(op=="restore"){page="flow";await Refresh(true,key);}
            else await Refresh();
            if(op=="trash")Notice("项目已移至回收站。");
            if(op=="purge")Notice("已永久删除项目记录和历史快照。");
        });
    }
    void TrashDialog(JsonNode p){
        if(p.S("status") is "planning" or "working" or "stopping"){Notice("请先在画布暂停项目，等任务停止后再删除。");return;}
        Ask("移至回收站？","将「"+p.S("title")+"」移至回收站。可随时恢复，工作区文件会保留。","移至回收站",()=>Act("trash",item:p),true);
    }
    FrameworkElement Bin(){
        var ids=trash.Select(p=>new{id=p.S("id"),rev=p.I("rev")}).ToArray();
        const string warning="项目记录、任务内容和历史快照将永久删除。工作区里的源文件、交付和已安装技能会保留。";
        var p=V(PageHead("回收站","共 "+ids.Length+" 个项目。恢复后可继续协作。",ids.Length==0?null:
            Btn("清空回收站",()=>Ask("永久删除全部 "+ids.Length+" 个项目？",warning,"确认清空",()=>Run(async()=>{
                await engine.Call("empty_trash",new{items=ids,confirmed=true});Dismiss();await Refresh();Notice("回收站已清空。");
            }),true),"trash-2","danger")));
        if(ids.Length==0)p.Put(Empty("回收站是空的","已删除的项目会先存放在这里。"));
        foreach(var n in trash){
            p.Put(ListItem("folder",n.S("title"),"移入时间    "+n.When("trashed")+"    ·    "+State(n.S("status")),
                H(Btn("恢复",()=>Act("restore",item:n),"archive-restore"),Btn("永久删除",()=>
                    Ask("永久删除「"+n.S("title")+"」？",warning,"确认永久删除",()=>Act("purge",item:n),true),"trash-2","danger").Gap(8))));
        }
        return p;
    }
    void DeleteNode(JsonNode n){
        var keys=new HashSet<string>{n.S("id")};
        foreach(var unit in workers)if(unit.Keys("depends").Any(keys.Contains))keys.Add(unit.S("id"));
        if(keys.Count==workers.Count()){
            Ask("全部任务都会受影响","该任务是其他所有任务的前置条件。你可以删除整个项目，或保留项目并调整方案。","删除整个项目",()=>TrashDialog(project),true);return;
        }
        var titles=workers.Where(u=>keys.Contains(u.S("id"))).Select(u=>u.S("id")+"    "+u.S("title"));
        Ask("删除任务及其下游任务？",string.Join("\n",titles)+"\n\n将重新计算审查范围，保留工作区原文件。下一次派工前可撤销。","删除 "+keys.Count+" 个任务",()=>{selected="";Act("remove_task",n.S("id"),affected:keys.ToArray());},true);
    }
    void Approve()=>Run(async()=>{
        var current=pid;var rev=revision;
        var data=await engine.Call("skills",new{id=pid});
        if(current!=pid||rev!=revision||page!="flow")return;
        ApprovalForm(data);
    });
    void ApprovalForm(JsonNode data){
        var editors=new Dictionary<string,TextBox>();
        var p=V(DesignSummary(),Label("接口约定"),Desc(project.S("contract")),Label("验收要求"),Desc(project.S("acceptance")));
        var enabled=data.A("items").Where(s=>s.B("enabled")).ToList();
        var summary=Join(enabled.Select(s=>s.S("title")+(s.S("source")=="official"&&s.S("status")=="missing"?"（联网下载）":"")));
        p.Put(Label("本轮技能"),Desc(summary==""?"未选择技能":summary));
        foreach(var n in workers){
            var note=Input(n.S("note"),1,1200);editors[n.S("id")]=note;
            p.Put(Rule().Gap(0,13),Label(n.S("id")+"   "+Role(n.S("role"))+"   /   "+n.S("title")),Desc(n.S("brief")),
                Mono(Join(n.Keys("paths"))),Desc("验收    "+n.S("check")),Txt("派工备注（可选）",12,Muted).Gap(0,5,0,5),note);
        }
        var submit=Btn("查看技能选择",()=>{Dismiss();Go("skills");},"puzzle","bare");
        p.Put(Row(null,Desc(project.B("skill_auto")?"派工前自动安装已选技能，部分技能需联网下载。":"派工前检查所选技能，缺失时会停止派工。"),submit).Gap(0,12));
        Dialog("确认分工与交付",p,"确认派工",()=>Act("approve",notes:editors.ToDictionary(e=>e.Key,e=>e.Value.Text)),700,"play");
    }
    void ReturnTask(bool replan,string key=""){
        var pick=Select(workers.Select(n=>(n.S("id"),n.S("id")+"    "+n.S("title"))),key);
        var reason=Input("",4,2000);
        Dialog(replan?"重新制定方案":"退回任务",V(replan?null:pick,Label("修改要求"),reason,
            Desc(replan?"架构师会重新规划，新的方案仍需你确认。":"将重新执行此任务、依赖它的下游任务和审查。工作区保留上一轮交付。")),
            replan?"重新规划":"退回并执行",()=>{if(reason.Text.Trim()==""){Notice("请填写修改要求。");return;}Act(replan?"replan":"revise",pick.Key(),reason.Text);});
    }
    void Overview(){
        var p=V(Label("项目目标"),Desc(project.S("goal")),Label("产品工作区"),Mono(workspace),DesignSummary());
        foreach(var (k,label) in new[]{("contract","接口约定"),("acceptance","验收要求"),("materials","补充约束")})
            if(project.S(k)!="")p.Put(Label(label),Desc(project.S(k)));
        foreach(var r in project.A("references"))p.Put(Label(r.S("name")),Desc(r.S("body")));
        Dialog(project.S("title"),p,"复制项目配置",()=>Create(source:project),680,"copy");
    }
    void Export(){
        var d=new SaveFileDialog{Filter="ZIP 压缩文件|*.zip",FileName="Rosette-"+pid[..8]+".zip",DefaultExt=".zip",OverwritePrompt=true};
        if(d.ShowDialog(this)!=true)return;
        Run(async()=>{await engine.Call("export",new{id=pid,native=d.FileName});Notice("项目文件与报告已导出。");});
    }
    FrameworkElement Files(){
        bool ready=project.S("status") is "ready" or "changes" or "done";
        var p=V(PageHead("交付文件",project.S("title"),ready?Btn("导出 ZIP",Export,"file-down","primary"):null));
        if(ready)p.Put(ListItem("file-text","REPORT.md",project["template"].S("name"),Btn("预览报告",()=>Run(async()=>{
            var r=await engine.Call("preview_report",new{id=pid});Info("交付报告",r.S("body"));
        }),"file-text")),Row(null,Desc(project.S("delivery")==""?"尚未保存到工作区":project.S("delivery")),
            H(project.S("delivery")==""?null:Btn("打开目录",()=>Reveal(project.S("delivery")),"folder-open"),Btn("另存一份",()=>Run(async()=>{
                await engine.Call("publish",new{id=pid});await Refresh();Notice("新副本已保存到产品工作区。");
            }),"copy").Gap(8))).Gap(0,0,0,17));
        if(!workers.Any())p.Put(Empty("等待分工","架构师制定方案后，这里会列出文件归属。"));
        foreach(var n in workers){
            var files=n["result"].A("files");
            foreach(var path in n.Keys("paths")){
                var file=files.FirstOrDefault(f=>f.S("path")==path);
                p.Put(ListItem("file-code-2",path,Role(n.S("role"))+"   ·   "+n.S("title"),file==null?Ui.Tag("等待交付"):
                    Btn("查看内容",()=>Dialog("交付预览",V(Mono(path),Input(file.S("content"),16,40000,true).Gap(0,14)),"复制内容",()=>{
                        Clipboard.SetText(file.S("content"));Notice("已复制文件内容。");
                    },760,"copy"),"file-text")));
            }
        }
        return p;
    }
    StackPanel historyList;
    TextBlock historyCount;
    FrameworkElement HistoryRow(JsonNode e){
        var task=e.S("task");
        return V(Row(H(Mono(e.When("time")).Wide(130),Txt(task==""?"项目":task,12,Wine,true).Wide(65)),Txt(e.S("msg"),13,Ink,false,true)).Gap(0,13,0,13),Rule());
    }
    string CountText()=>project.S("title")+"    /    最近 "+project.A("events").Count+" 条";
    FrameworkElement History(){
        historyList=V();historyCount=Desc(CountText());
        foreach(var e in project.A("events"))historyList.Put(HistoryRow(e));
        return V(Row(null,V(Txt("运行记录",23,Ink,true),historyCount),Btn("项目要求",Overview,"clipboard-list")).Gap(0,0,0,22),historyList);
    }
    void AppendHistory(JsonNode before){
        var events=project.A("events");
        int added=Math.Min(events.Count,revision-before.I("rev"));
        var view=Body.Content as ScrollViewer;
        var y=view?.VerticalOffset??0;
        if(added<0||added==events.Count){RefreshPage(History());return;}
        for(int i=added-1;i>=0;i--)historyList.Children.Insert(0,HistoryRow(events[i]));
        while(historyList.Children.Count>events.Count)historyList.Children.RemoveAt(historyList.Children.Count-1);
        historyCount.Text=CountText();
        if(y>0&&added>0){
            historyList.UpdateLayout();
            view.ScrollToVerticalOffset(y+historyList.Children.OfType<FrameworkElement>().Take(added).Sum(e=>e.ActualHeight));
        }
    }
}
