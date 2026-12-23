using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace Rosette;

public partial class Shell {
    FrameworkElement DesignSummary(){
        var body=V(Label("交付目标"),Txt(project["quality"].S("target"),14,Wine,true),Label("模块与实现路线"));
        foreach(var m in project.A("modules"))
            body.Put(Desc(Join([Kind(m.S("kind")),Family(m.S("family")),m.S("model"),m.S("route"),m.S("tool")])));
        foreach(var app in project.A("tool_status")){
            var present=app.S("state")=="detected";
            body.Put(Txt(app.S("module")+"  ·  "+app.S("name")+(present?"   已检测到":"   未检测到，可前往软件支持绑定。交付要求保持不变。"),
                13,present?Green:Wine,false,true).Gap(0,4));
        }
        body.Put(ModelSummary());
        var docs=SelectedDocuments(project).ToList();
        body.Put(Label("交付文档  ·  "+docs.Count+" 份"),Desc(DocumentNames(docs.Select(t=>t.Key))));
        if(project.A("decisions").Count>0)body.Put(Label("已确认的需求"));
        foreach(var q in project.A("decisions")){
            body.Put(Desc(q.S("question")),Txt(q.S("answer"),14,Ink,true,true));
            var links=Wrap();
            foreach(var num in q.A("images")){
                var seq=num.GetValue<int>();
                links.Put(Btn("答复图片 "+seq,()=>Run(async()=>{
                    var r=await engine.Call("answer_image",new{id=pid,seq});
                    using var stream=new MemoryStream(Convert.FromBase64String(r.S("png")));
                    PreviewAnswer(BitmapFrame.Create(stream,BitmapCreateOptions.None,BitmapCacheOption.OnLoad));
                }),"arrow-up-right","rose").Gap(0,6,6));
            }
            body.Put(links);
        }
        return body;
    }

    static void CheckDimensions(BitmapSource image){
        if(image==null||image.PixelWidth>16000||image.PixelHeight>16000||(long)image.PixelHeight*image.PixelWidth>32000000)
            throw new InvalidDataException("请选择不超过 3200 万像素的图片。");
    }
    static BitmapSource ReadAnswerImage(string path){
        using var stream=File.OpenRead(path);
        if(stream.Length>24*1024*1024)throw new InvalidDataException("源图片不能超过 24 MB。");
        var source=BitmapDecoder.Create(stream,BitmapCreateOptions.DelayCreation,BitmapCacheOption.None).Frames[0];
        CheckDimensions(source);
        // Copy decoded pixels before closing the original. Do not retain file metadata.
        return new WriteableBitmap(source);
    }
    static (BitmapSource preview,byte[] bytes) EncodeAnswer(BitmapSource image){
        CheckDimensions(image);
        var ratio=Math.Min(1,1600d/Math.Max(image.PixelWidth,image.PixelHeight));
        if(ratio<1)image=new TransformedBitmap(image,new ScaleTransform(ratio,ratio));
        var pixels=new WriteableBitmap(image);
        pixels.Freeze();
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(pixels));
        using var stream=new MemoryStream();encoder.Save(stream);
        if(stream.Length>4*1024*1024)throw new InvalidDataException("压缩后仍超过 4 MB，请裁剪到关键区域后重试。");
        return (pixels,stream.ToArray());
    }
    void PreviewAnswer(BitmapSource source){
        var view=new Window{Owner=this,Title="答复图片 · Rosette",WindowStartupLocation=WindowStartupLocation.CenterOwner,
            Width=Math.Min(Width*.88,Math.Max(380,source.PixelWidth+35)),Height=Math.Min(Height*.85,Math.Max(300,source.PixelHeight+60)),
            Background=C(Paper),Content=new Image{Source=source,Stretch=Stretch.Uniform,Margin=new Thickness(10)}};
        view.PreviewKeyDown+=(_,e)=>{if(e.Key==Key.Escape)view.Close();};
        view.ShowDialog();
    }
    static TextBox QuestionText(string text){
        var t=new TextBox{Text=text,IsReadOnly=true,TextWrapping=TextWrapping.Wrap,
            BorderThickness=new Thickness(0),Background=Brushes.Transparent,Padding=new Thickness(0),
            VerticalContentAlignment=VerticalAlignment.Center,FontSize=15,FontWeight=FontWeights.SemiBold};
        return t;
    }
    void CopyQuestion(string text){
        try{Clipboard.SetText(text);Notice("已复制到剪贴板。");}
        catch(System.Runtime.InteropServices.COMException){Notice("剪贴板正在被占用，请稍后重试。");}
    }
    void Clarify(){
        var editors=new List<TextBox>();
        var images=new Dictionary<string,List<byte[]>>();
        var questions=project.A("questions");
        static string Full(JsonNode q)=>q.S("question")+"\n"+q.S("why")+
            (q.Keys("options").Length>0?"\n建议选项  "+Join(q.Keys("options")):"");
        var form=V(Row(null,Txt("第 "+project.I("rounds")+" 轮  ·  "+questions.Count+" 个问题",14,Ink,true),
            Btn("复制全部问题",()=>CopyQuestion(string.Join("\n\n",questions.Select((q,i)=>$"{i+1}. {Full(q)}"))),"copy","bare")),
            Desc("可直接粘贴截图，也可以只发图片。每题最多 3 张，每轮共 6 张。图片随项目保存在本机，仅发给架构师模型，提交前请遮挡敏感信息。"));
        foreach(var q in questions){
            var box=Input(project["answer_draft"].S(editors.Count.ToString()),2,2000);
            var key=editors.Count.ToString();
            var photos=images[key]=[];
            editors.Add(box);
            var opts=Wrap();
            foreach(var option in q.Keys("options").Append("请架构师建议")){
                var label=option;
                var optionBtn=Btn(label,()=>{box.Text=label;box.Focus();box.CaretIndex=box.Text.Length;},"","rose");
                optionBtn.MaxWidth=310;
                optionBtn.ToolTip=label;
                opts.Put(optionBtn.Gap(0,4,8,4));
            }
            var thumbs=Wrap();
            void Attach(Func<BitmapSource> source){
                if(photos.Count>=3||images.Values.Sum(x=>x.Count)>=6){Notice("每题最多 3 张，每轮最多 6 张图片。");return;}
                try{
                    var (preview,bytes)=EncodeAnswer(source());
                    photos.Add(bytes);
                    var tile=H();
                    var photo=new Image{Source=preview,Height=54,Width=83,Stretch=Stretch.Uniform};
                    tile.Put(Tap(photo,()=>PreviewAnswer(preview),Paper,Line,3).Hint("查看大图"),
                        Btn("",()=>{photos.Remove(bytes);thumbs.Children.Remove(tile);},"x","bare").Hint("移除图片"));
                    thumbs.Put(tile.Gap(0,6,10,0));
                }catch(InvalidDataException e){Notice(e.Message);}
                catch(Exception){Notice("无法读取图片，请重新截图或选择 PNG、JPG、BMP 文件。");}
            }
            void Pick(){
                var files=new OpenFileDialog{Filter="图片|*.png;*.jpg;*.jpeg;*.bmp",Multiselect=true};
                if(files.ShowDialog(this)==true)foreach(string path in files.FileNames)Attach(()=>ReadAnswerImage(path));
            }
            bool Paste(){
                try{
                    if(Clipboard.ContainsImage()){
                        Attach(()=>new FormatConvertedBitmap(Clipboard.GetImage(),PixelFormats.Bgr24,null,0));
                        return true;
                    }
                    if(Clipboard.ContainsFileDropList()){
                        var files=Clipboard.GetFileDropList().Cast<string>().Where(f=>new[]{".png",".jpg",".jpeg",".bmp"}.Contains(Path.GetExtension(f).ToLowerInvariant())).ToArray();
                        foreach(var path in files)Attach(()=>ReadAnswerImage(path));
                        return files.Length!=0;
                    }
                }catch(System.Runtime.InteropServices.COMException){Notice("剪贴板正在被占用，请重试。");}
                return false;
            }
            box.PreviewKeyDown+=(_,e)=>{
                if(e.Key==Key.V&&Keyboard.Modifiers==ModifierKeys.Control)e.Handled=Paste();
            };
            if(test!=null)box.Tag=(Action<Func<BitmapSource>>)Attach;
            form.Put(Rule().Gap(0,12,0,10),
                Row(null,QuestionText(q.S("question")),Btn("",()=>CopyQuestion(Full(q)),"copy","bare").Hint("复制本题及建议")),
                Desc(q.S("why")),opts,box.Gap(0,6),thumbs,
                H(Btn("选择图片",Pick,"folder-open","bare"),Btn("粘贴截图",()=>{if(!Paste())Notice("剪贴板里没有图片。");},"copy","bare"),
                  Txt("Ctrl + V",12,Muted).Gap(4)));
        }
        form.Put(Btn("保存文字草稿",()=>{
            if(images.Values.Any(v=>v.Count>0)){Notice("草稿只保存文字，提交答复时可保存图片。");return;}
            Act("save_answers",notes:editors.Select((v,i)=>(v,i)).ToDictionary(e=>e.i.ToString(),e=>e.v.Text));
        },"file-text").Gap(0,8));
        Dialog("架构师需要你确认",form,"提交答复",()=>{
            for(int i=0;i<editors.Count;i++)if(string.IsNullOrWhiteSpace(editors[i].Text)&&images[i.ToString()].Count==0){
                editors[i].BringIntoView();editors[i].Focus();Notice("请逐项回答，可发图片或选择请架构师建议。");return;
            }
            var lead=project["role_models"].S("lead");
            if(lead=="")lead=project.S("codex_model");
            var caps=modelCatalog?.IsCompletedSuccessfully==true?modelCatalog.Result["capabilities"]:null;
            var model=lead!=""?caps?[lead]:caps?.AsObject().Select(c=>c.Value).FirstOrDefault(c=>c.B("primary"));
            if(images.Values.Any(x=>x.Count>0)&&model?["images"]?.GetValue<bool>()==false){
                Notice("架构师模型不支持图片。请先切换模型，或移除图片后用文字回复。");return;
            }
            Act("answer",notes:editors.Select((b,i)=>(b,i)).ToDictionary(x=>x.i.ToString(),x=>x.b.Text),images:images);
        },720,"send");
    }

    FrameworkElement Templates(){
        var list=V(PageHead("文档模板","在新建项目或交付文件中为每份文档选择模板。项目保留所选版本。",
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
        list.Put(Desc("支持 UTF-8 编码的 .md 和 .txt。可插入项目字段或固定正文。工程交付报告始终保留审查结论。").Gap(0,20));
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
            Label("正文 · Markdown 或纯文本"),content,Desc("模板保存在本机，可用于任何交付文档。文档要点随文档类型变化，缺少依据的字段会标记待补充。")),
            "保存模板",()=>SaveTemplate(new{key,name=title.Text,body=content.Text}),735);
    }
    void SaveTemplate(object args)=>Run(async()=>{
        meta=await engine.Call("template",args);Dismiss();Render();Notice("模板库已更新。");
    });

    FrameworkElement Lessons(){
        var cases=project.A("incidents");
        var matches=project.A("matched_rules");
        var body=V(PageHead("项目复盘",project.S("title")+"    ·    "+cases.Count+" 条记录，"+cases.Count(c=>c.S("rule")!="")+" 条已启用经验"));
        var inherited=V();
        foreach(var row in matches){
            inherited.Put(Label(Role(row.S("role"))+"   ·   "+(row.S("origin")==pid?"当前项目":row.S("title"))),Desc(row.S("rule")));
        }
        body.Put(Box(V(Txt("只复用你确认的文字",15,Ink,true),Desc("原始日志和文件保留在原项目。每次派工按岗位选取最近 8 条适用经验。"),
            matches.Count>0?Section("架构师可参考的经验与来源  ·  "+matches.Count,inherited):null),Paper,16,9,Line));
        var decisions=V();
        foreach(var task in workers.Where(t=>t["receipt"].S("decision")!=""&&!cases.Any(c=>c.A("decision_key").FirstOrDefault().S()==t.S("id")&&c.A("decision_key").LastOrDefault().S()==t.S("edition")))){
            var button=Btn("提炼经验",()=>SaveDecision(task),"plus");
            button.IsEnabled=!IsRunning;
            decisions.Put(ListItem(RoleIcon(task.S("role")),task.S("id")+"   "+task.S("title"),Brief(task["receipt"].S("decision"),100),button));
        }
        if(decisions.Children.Count>0)body.Put(Section("从本轮接口决策中提炼经验  ·  "+decisions.Children.Count,decisions,cases.Count==0).Gap(0,16));
        var search=Input("",1,100);
        var results=V();
        void Filter(){
            results.Children.Clear();
            foreach(var row in cases){
                var note=row.S("rule");
                var title=row.S("source")+"    ·    "+Role(row.S("role"))+"    "+row.When("time");
                if(!(title+row.S("problem")+note).Contains(search.Text.Trim(),StringComparison.OrdinalIgnoreCase))continue;
                var button=Btn(note==""?"提炼经验":"管理经验",()=>Lesson(row),note==""?"plus":"pencil");
                button.IsEnabled=!IsRunning;
                results.Put(ListItem(RoleIcon(row.S("role")),title,Brief(row.S("problem"),110)+(note==""?"":"\n"+(row.S("scope")=="project"?"仅本项目":"同类项目")+"    "+Brief(note,100)),button));
            }
            if(results.Children.Count==0)results.Put(Desc(cases.Count==0?"任务退回、审查意见和工具错误会记录在这里。":"没有匹配的复盘记录。"));
        }
        search.TextChanged+=(_,_)=>Filter();Filter();
        body.Put(Label("搜索岗位、问题或经验"),search,results);
        if(IsRunning)body.Put(Desc("任务结束或暂停后可编辑复盘。"));
        return body;
    }
    ComboBox Scope(string current)=>Select(new[]{("project","仅本项目"),("related","本项目及同系列、同路线的项目")},current);
    void SaveDecision(JsonNode task){
        var rule=Input("",4,500);
        var scope=Scope("project");
        Dialog("从接口决策提炼经验",V(Label("本轮决策"),Fold(task["receipt"].S("decision"),260),
            Label("以后如何处理"),rule,Label("适用范围"),scope,Desc("仅保存你写下的规则。跨项目使用前，请去掉专有参数和敏感信息。")),
            "保存经验",()=>{
                if(string.IsNullOrWhiteSpace(rule.Text)){Notice("请填写经验。");return;}
                Act("decision",task.S("id"),rule.Text,scope:scope.Key());
            });
    }
    void Lesson(JsonNode item){
        var rule=Input(item.S("rule"),4,500);
        var scope=Scope(item.S("scope")==""&&item.S("rule")!=""?"related":item.S("scope"));
        var form=V(Label(item["decision_key"]!=null?"接口决策":"问题"),Desc(item.S("problem")));
        if(item.S("suggestion")!="")form.Put(Label("审查员建议"),Desc(item.S("suggestion")));
        form.Put(Label("下次应如何处理"),rule,Label("适用范围"),scope,Desc("只发送你填写的规则，后续任务生效。清空保存即可停用。移入回收站的项目不再提供经验。"));
        Dialog("记录可复用的经验",form,"保存经验",()=>Act("lesson",item.S("id"),rule.Text,scope:scope.Key()));
    }
}
