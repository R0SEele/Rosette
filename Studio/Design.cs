namespace Rosette;

public partial class Shell {
    FrameworkElement DesignSummary(){
        var body=V(Label("模块与实现路线"));
        foreach(var m in project.A("modules"))
            body.Put(Desc(Join([Kind(m.S("kind")),Family(m.S("family")),m.S("model"),m.S("route"),m.S("tool")])));
        foreach(var app in project.A("tool_status")){
            var present=app.S("state")=="detected";
            body.Put(Txt(app.S("module")+"  ·  "+app.S("name")+(present?"   已检测到":"   未检测到，先交付源码和导入步骤。可前往软件支持绑定。"),
                13,present?Green:Wine,false,true).Gap(0,4));
        }
        if(project["template"]!=null)body.Put(Label("文档模板"),Desc(project["template"].S("name")));
        if(project.A("decisions").Count>0)body.Put(Label("已确认的需求"));
        foreach(var q in project.A("decisions"))body.Put(Desc(q.S("question")),Txt(q.S("answer"),14,Ink,true,true));
        return body;
    }

    void Clarify(){
        var editors=new List<TextBox>();
        var form=V(Txt(project.S("goal"),15,Ink,true,true),Desc("第 "+project.I("rounds")+" 轮提问。选择建议或自己填写，提交后架构师将继续规划。"));
        foreach(var q in project.A("questions")){
            var box=Input("",2,600);
            editors.Add(box);
            var opts=Wrap();
            foreach(var option in q.Keys("options").Append("请架构师建议")){
                var label=option;
                var optionBtn=Btn(label,()=>{box.Text=label;box.Focus();box.CaretIndex=box.Text.Length;},"","rose");
                optionBtn.MaxWidth=310;
                optionBtn.ToolTip=label;
                opts.Put(optionBtn.Gap(0,4,8,4));
            }
            form.Put(Rule().Gap(0,15,0,15),Txt(q.S("question"),15,Ink,true,true),Desc(q.S("why")),opts,box.Gap(0,6));
        }
        Dialog("架构师需要你确认",form,"提交答复",()=>{
            foreach(var box in editors)if(string.IsNullOrWhiteSpace(box.Text)){box.Focus();Notice("请逐项回答，也可选择请架构师建议。");return;}
            Act("answer",notes:editors.Select((b,i)=>(b,i)).ToDictionary(x=>x.i.ToString(),x=>x.b.Text));
        },690,"send");
    }

    FrameworkElement Templates(){
        var list=V(PageHead("文档模板","在新建项目中选择。每个项目保留所选模板的副本，后续修改不会改变历史报告。",
            H(Btn("导入模板",()=>{
                var file=Open("UTF-8 模板|*.md;*.txt");
                if(file!=null)Run(async()=>{
                    var data=await engine.Call("template_read",new{native=file});
                    EditTemplate("",Path.GetFileNameWithoutExtension(file),data.S("body"));
                });
            },"folder-open"),Btn("新建模板",()=>EditTemplate("","","# {{项目名称}}\n\n{{项目目标}}\n\n## 实现路线\n{{实现路线}}\n\n## 验证\n{{审查结果}}"),"plus","primary").Gap(8))));
        foreach(var personal in new[]{true,false}){
            var group=meta.Map("templates").Where(k=>k.Key.StartsWith("user-")==personal).ToList();
            if(group.Count==0)continue;
            list.Put(Label(personal?"我的模板":"内置模板"),Rule());
            foreach(var (key,item) in group){
                string title=item.S("name"),body=item.S("body");
                var fields=meta.Keys("fields").Where(f=>body.Contains("{{"+f+"}}"));
                list.Put(ListItem("file-text",title,Join(fields),H(
                    Btn(personal?"编辑":"查看与复制",()=>EditTemplate(personal?key:"",personal?title:title+" 副本",body),personal?"pencil":"copy"),
                    personal?Btn("",()=>Ask("删除模板？","已创建项目会保留自己的副本。","删除模板",()=>SaveTemplate(new{key,remove=true}),true),"trash-2","bare").Hint("删除模板").Gap(6):null)));
            }
        }
        list.Put(Desc("支持 UTF-8 编码的 .md 和 .txt。模板可以是固定正文，也可以插入项目字段。报告末尾会保留独立审查结论。").Gap(0,20));
        return list;
    }
    void EditTemplate(string key,string name,string body){
        var title=Input(name,1,60);
        var content=Input(body,12,16000);
        var fields=Wrap();
        foreach(var field in meta.Keys("fields")){
            fields.Put(Btn(field,()=>{
                int pos=content.SelectionStart;
                var slot="{{"+field+"}}";
                content.SelectedText=slot;content.Focus();content.CaretIndex=pos+slot.Length;
            },"","rose").Gap(0,3,6,3));
        }
        Dialog(key==""?"保存为我的模板":"编辑模板",V(Label("模板名称"),title,Label("点击字段插入光标位置"),fields,
            Label("正文 · Markdown 或纯文本"),content,Desc("模板用于生成 REPORT.md。所选正文会提供给项目团队，请移除敏感内容。")),
            "保存模板",()=>SaveTemplate(new{key,name=title.Text,body=content.Text}),735);
    }
    void SaveTemplate(object args)=>Run(async()=>{
        meta=await engine.Call("template",args);Dismiss();Render();Notice("模板库已更新。");
    });

    FrameworkElement Lessons(){
        var cases=project.A("incidents");
        var body=V(PageHead("项目复盘",project.S("title")+"    ·    "+cases.Count+" 条记录，"+cases.Count(c=>c.S("rule")!="")+" 条已启用经验"),
            Box(V(Txt("只复用你确认过的经验",14,Ink,true),Desc("失败记录和审查意见保存在本项目。写入经验的内容会提供给当前项目和同系列、同路线项目的架构师、对应岗位与审查员。请先去掉敏感信息。")),Paper,16,9,Line));
        if(cases.Count==0)body.Put(Empty("还没有问题记录","任务失败、审查问题、人工退回或工程工具报错时，会在这里留下记录。").Gap(0,19));
        foreach(var row in cases){
            var note=row.S("rule");
            var button=Btn(note==""?"提炼经验":"管理经验",()=>Lesson(row),note==""?"plus":"pencil");
            button.IsEnabled=!IsRunning;
            body.Put(ListItem(RoleIcon(row.S("role")),row.S("source")+"    ·    "+Role(row.S("role"))+"    "+row.When("time"),
                row.S("problem")+(note==""?"":"\n已启用    "+note),button));
        }
        if(IsRunning)body.Put(Desc("任务结束或暂停后可编辑复盘。"));
        return body;
    }
    void Lesson(JsonNode item){
        var rule=Input(item.S("rule"),4,500);
        var form=V(Label("问题"),Desc(item.S("problem")));
        if(item.S("suggestion")!="")form.Put(Label("审查员建议"),Desc(item.S("suggestion")));
        form.Put(Label("下次应如何处理"),rule,Desc("只发送你填写的规则，后续任务生效。清空保存即可停用。移入回收站的项目不再提供经验。"));
        Dialog("记录可复用的经验",form,"保存经验",()=>Act("lesson",item.S("id"),rule.Text));
    }
}
