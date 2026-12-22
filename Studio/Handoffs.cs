namespace Rosette;

public partial class Shell {
    void ResumeTeam(){
        var question=project.S("interface_help");
        if(question==""){Act("resume");return;}
        var answer=Input("",4,2000);
        Dialog("补充接口条件",V(Desc(question),Label("已确认的参数或处理原则"),answer,
            Desc("工程师会依据补充内容继续。本轮允许同一对任务再往返 3 次。")),"继续协作",()=>{
                if(string.IsNullOrWhiteSpace(answer.Text)){Notice("请填写补充条件。");return;}
                Act("resume",note:answer.Text);
            },580,"play");
    }
    void Handoffs(){
        var view=project;
        var latest=view["shared"];
        var snapshot=latest.S("path");
        var list=V();
        if(snapshot!=""){
            var title=$"最近快照   V{view.I("share_seq")}    ·    {latest.I("count")} 个文件";
            list.Put(Box(V(Row(null,Txt(title,16,Ink,true),Btn("打开快照",()=>Reveal(snapshot),"folder-open").Hint(snapshot)),
                Desc("快照保留每次提交。返工状态以下方任务为准，外部修改不会同步。")),Paper,14,10,Line));
        }
        var requests=view.A("requests").Reverse().ToList();
        if(requests.Count>0){
            var history=V();
            var waiting=requests.Count(r=>r["answered"]==null);
            foreach(var r in requests){
                var action=r.S("action") switch{"depend"=>"补充依赖","ask"=>"核实接口","arbitrate"=>"架构师协调",_=>"请求修改"};
                var answer=r["answered"]==null?"等待交接":"已交接 · 第 "+r.I("answered")+" 版";
                history.Put(Box(V(Row(null,Txt(r.S("from_task")+"  →  "+r.S("to")+"    "+action,14,Ink,true),
                    Ui.Tag(answer,r["answered"]!=null)),Mono(r.S("path")).Gap(0,5),Fold(r.S("reason"),150),
                    r.S("advice")==""||r.S("advice")==r.S("answer")?null:Fold("处理意见    "+r.S("advice"),160),
                    r.S("answer")==""?null:Fold("回复    "+r.S("answer"),180)),Card,12,9,Line).Gap(0,0,0,6));
            }
            list.Put(Section($"协作记录    {requests.Count} 条   ·   {waiting} 条待交接",history,waiting>0).Gap(0,14));
        }
        var picker=Select(new[]{("","全部任务"),("wait","尚未提交"),("links","含接口核对")}).Wide(175);
        var rows=V();
        list.Put(Row(null,Txt("任务与文件来源",16,Ink,true),picker).Gap(0,16,0,13),rows);
        void Filter(){
        rows.Children.Clear();
        foreach(var task in workers){
            var receipt=task["receipt"];
            var done=task.S("state")=="done";
            if(picker.Key()=="wait"&&done||picker.Key()=="links"&&receipt.A("bindings").Count==0)continue;
            string version=done?(receipt==null?"接手的源码":"第 "+task.I("edition")+" 版"):State(VisualState(task));
            var head=task.S("id")+"    "+Role(task.S("role"))+"    /    "+task.S("title");
            var panel=V(Row(null,Txt(head,15,Ink,true,true),Ui.Tag(version,done)));
            var details=V(Label("负责文件"),Mono(Join(task.Keys("paths"))));
            if(receipt!=null){
                if(receipt.S("decision")!="")panel.Put(Fold(receipt.S("decision"),115));
                var reads=receipt.Keys("reads").ToHashSet();
                if(receipt.A("files").Count>0)details.Put(Label("上游文件"));
                foreach(var f in receipt.A("files")){
                    string owner=f.S("owner"),path=f.S("path");
                    string evidence=reads.Contains(path)?"已读取":"可读取";
                    var origin=$"{owner}  ·  第 {receipt["inputs"].I(owner)} 版";
                    details.Put(Row(Txt(origin,13,Muted).Wide(106),Txt(path,13).Hint(path+"\nSHA-256    "+f.S("sha256")),
                        Txt(evidence,12,reads.Contains(path)?Green:Muted)).Gap(0,6));
                }
                foreach(var link in receipt.A("bindings")){
                    details.Put(Box(V(Txt("两处原文一致    "+link.S("value"),13,Green,true),
                        Mono(link.S("source")+"    "+link.S("source_line")).Gap(0,6),
                        Mono(link.S("path")+"    "+link.S("line")).Gap(0,4)),Paper,10,7).Gap(0,7));
                }
                foreach(var check in receipt.Keys("checks"))details.Put(Desc(check));
            }else if(!done){
                var deps=workers.Where(m=>task.Keys("depends").Contains(m.S("id")));
                var waiting=Join(deps.Where(m=>m.S("state")!="done").Select(m=>m.S("title")));
                panel.Put(Desc(waiting!=""?"等待 "+waiting:deps.Any()?"前置成果已就绪":"可独立工作"));
            }
            var summary=receipt==null?"查看文件":$"已读 {receipt.A("reads").Count} 份上游文件   ·   核对 {receipt.A("bindings").Count} 项接口值";
            panel.Put(Section(summary,details,picker.Key()=="links"||task.S("id")==selected).Gap(0,8));
            rows.Put(Box(panel,Card,14,9,Line).Gap(0,0,0,8));
        }
        if(rows.Children.Count==0)rows.Put(Desc("当前没有符合条件的任务。"));
        }
        picker.SelectionChanged+=(_,_)=>Filter();Filter();
        if(view.A("engineering_notes").Count>0){
            var notes=V();
            foreach(var entry in view.A("engineering_notes").Reverse()){
                notes.Put(Label(entry.S("task")+"   ·   第 "+entry.I("edition")+" 版"),Fold(entry.S("text"),160));
            }
            list.Put(Section("历次接口决策",notes));
        }
        if(view.S("status") is "paused" or "failed" && view.S("interface_help")=="")
            list.Put(Rule().Gap(0,12),Desc("若本机 Codex 不支持工程会话，可以保留已提交的任务，改用文本分批交付。"),
                Btn("切换兼容模式",()=>Ask("切换为分批模式并继续？","保留已提交成果和磁盘快照，清除尚未提交的独立副本。后续任务不再使用共享工程工具。","切换并继续",()=>Act("resume",compatibility:true)),"refresh-cw"));
        Dialog("工程交接",list,width:700);
    }
}
