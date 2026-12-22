namespace Rosette;

public partial class Shell {
    JsonNode DocType(string id)=>meta["document_types"][id];
    IEnumerable<KeyValuePair<string,JsonNode>> SelectedDocuments(JsonNode source){
        if(source?["documents"]!=null)return source.Map("documents");
        if(source!=null)return new Dictionary<string,JsonNode>{{"delivery",source["template"]??meta["templates"]["delivery"]}};
        return meta["document_presets"].Keys("基础交接").ToDictionary(k=>k,k=>meta["templates"][k]);
    }
    Dictionary<string,string> DocumentKeys(JsonNode source){
        var choices=new Dictionary<string,string>();
        foreach(var (id,layout) in SelectedDocuments(source)){
            var same=meta.Map("templates").FirstOrDefault(t=>
                (t.Key==id||t.Key=="compact"||t.Key.StartsWith("user-"))&&JsonNode.DeepEquals(t.Value,layout));
            choices[id]=same.Key??"@saved";
        }
        return choices;
    }
    string DocumentNames(IEnumerable<string> keys){
        var names=keys.Select(k=>DocType(k).S("name")).ToList();
        return names.Count==0?"仅交付工程文件":Join(names);
    }
    FrameworkElement DocumentSelector(JsonNode source,Dictionary<string,string> choices){
        var description=Txt("",13,Muted);
        var count=Txt("",13,Ink,true).Gap(0,0,10);
        void Update(){
            description.Text=DocumentNames(choices.Keys);
            description.ToolTip=description.Text;
            count.Text="交付文档  ·  "+choices.Count+" 份";
        }
        Update();
        var edit=Btn("选择文档",()=>DocumentDialog(source,choices,Update),"file-text");
        return Row(count,description,edit.Gap(10)).Gap(0,14,0,6);
    }

    void DocumentDialog(JsonNode source,Dictionary<string,string> choices,Action onDraft=null){
        bool draft=onDraft!=null;
        if(!draft&&IsRunning){Notice("请先暂停项目并等待任务停止，再调整交付文档。");return;}
        var saved=SelectedDocuments(source).ToDictionary(x=>x.Key,x=>x.Value);
        var items=meta.Map("document_types").ToList();
        var groups=items.GroupBy(x=>x.Value.S("group")).ToList();
        var checks=new Dictionary<string,CheckBox>();
        var menus=new Dictionary<string,ComboBox>();
        var counts=new Dictionary<string,TextBlock>();
        var pages=new Dictionary<string,StackPanel>();
        var nav=V();
        var display=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch};
        var total=Txt("",14,Wine,true);
        void Update(){
            int n=checks.Values.Count(x=>x.IsChecked==true);
            total.Text=$"已选 {n} / {items.Count} 份";
            foreach(var group in groups)
                counts[group.Key].Text=group.Count(x=>checks[x.Key].IsChecked==true)+" / "+group.Count();
        }
        void Preset(IEnumerable<string> ids){
            var set=ids.ToHashSet();
            foreach(var (id,c) in checks)c.IsChecked=set.Contains(id);
            Update();
        }
        void Show(string name){
            nav.Children.Clear();
            foreach(var group in groups){
                var key=group.Key;
                bool active=name==key;
                var color=active?Wine:Muted;
                counts[key]=Txt("",12,color);
                var button=Tap(Row(null,Txt(key,13,color,active),counts[key]),()=>Show(key),active?Pale:"Transparent",pad:10);
                button.Tag="group:"+key;
                nav.Put(button.Tall(40).Gap(0,0,0,4));
            }
            display.Content=pages[name];
            Update();
        }
        foreach(var group in groups){
            var rows=pages[group.Key]=V();
            foreach(var (id,info) in group){
                var options=new List<(string,string)>{(id,"标准版"),("compact","精简版")};
                if(saved.TryGetValue(id,out var prior)&&!meta.Map("templates").Any(t=>
                    (t.Key==id||t.Key=="compact"||t.Key.StartsWith("user-"))&&JsonNode.DeepEquals(t.Value,prior)))
                    options.Add(("@saved",prior.S("name")+" · 项目副本"));
                options.AddRange(meta.Map("templates").Where(t=>t.Key.StartsWith("user-")).Select(t=>(t.Key,t.Value.S("name"))));
                var menu=menus[id]=Select(options,choices.GetValueOrDefault(id,id)).Wide(156);
                menu.Tag="layout:"+id;
                foreach(ComboBoxItem entry in menu.Items)entry.ToolTip=entry.Content;
                var check=checks[id]=Check(info.S("name"),choices.ContainsKey(id));
                check.Tag="document:"+id;
                var preview=V();
                var path=Mono(info.S("path"));
                bool open=false;
                void Sync(){
                    menu.IsEnabled=check.IsChecked==true;
                    var layout=menu.Key()=="@saved"?saved[id]:meta["templates"][menu.Key()];
                    menu.ToolTip=layout.S("name");
                    preview.Children.Clear();
                    if(open)preview.Put(path.Gap(0,9),Reading(layout.S("body"),220).Gap(0,7,0,6));
                }
                check.Checked+=(_,_)=>{Sync();Update();};
                check.Unchecked+=(_,_)=>{Sync();Update();};
                menu.SelectionChanged+=(_,_)=>Sync();
                Sync();
                var sample=Btn("预览模板",()=>{open=!open;Sync();},"file-text","bare").Hint("展开或收起模板及文件名");
                var text=V(check,Txt(info.S("purpose"),12,Muted,false,true).Gap(0,0,10)).Hint(info.S("path"));
                rows.Put(Row(null,text,H(menu,sample.Gap(3))).Gap(0,10,0,12),preview,Rule());
            }
        }
        Show(groups[0].Key);
        var shortcuts=Wrap();
        foreach(var (name,list) in meta.Map("document_presets"))
            shortcuts.Put(Btn(name,()=>Preset(list.AsArray().Select(v=>v.S()))).Gap(0,0,6,6));
        shortcuts.Put(Btn("全选",()=>Preset(checks.Keys),"","bare"),Btn("清空",()=>Preset([]),"","bare"));
        bool complete=!draft&&source.S("status") is "ready" or "changes" or "done";
        var publish=Check("同时在工作区另存一份完整交付，保留原目录",true);
        bool canPublish=complete&&source.S("workspace")!="";
        var panel=V(Row(null,Txt("工程源文件和必要配置始终保留。每份文档可单独选模板。",13,Muted,false,true),total),
            shortcuts.Gap(0,15,0,6),Rule(),Row(nav.Wide(152).Gap(0,10,22),display),
            Desc("标准版按文档类型组织章节。可在「文档模板」导入自己的模板。").Gap(0,16,0,6),
            complete?Desc("本轮已完成审查。新增文档将使用现有记录，缺失内容会标记为待补充。"):null,
            canPublish?publish:null);
        if(draft){
            var previous=Sheet.Child;
            var width=Sheet.Width;
            var scroll=Descendants<ScrollViewer>(previous).FirstOrDefault();
            var offset=scroll?.VerticalOffset??0;
            restoreDraft=()=>{
                Sheet.Width=width;Sheet.Child=previous;
                Dispatcher.BeginInvoke(()=>scroll?.ScrollToVerticalOffset(offset),DispatcherPriority.Loaded);
            };
        }
        Dialog("选择交付文档",panel,draft?"应用选择":"保存选择",()=>{
            var picked=checks.Where(kv=>kv.Value.IsChecked==true).ToDictionary(kv=>kv.Key,kv=>menus[kv.Key].Key());
            if(draft){
                choices.Clear();
                foreach(var (k,v) in picked)choices[k]=v;
                onDraft();Dismiss();return;
            }
            Run(async()=>{
                var r=await engine.Call("documents",new{id=source.S("id"),rev=source.I("rev"),documents=picked,publish=canPublish&&publish.IsChecked==true});
                Dismiss();await Refresh();Notice(r.S("message"));
            });
        },800);
    }
    void EditDocuments()=>DocumentDialog(project,DocumentKeys(project));
    void PreviewDocument(string kind)=>Run(async()=>{
        var r=await engine.Call("preview_document",new{id=pid,kind});
        var body=r.S("body");
        PreviewText(DocType(kind).S("name"),DocType(kind).S("path"),body,ask:()=>Discuss(project,"lead",DocType(kind).S("path")));
    });
}
