namespace Rosette;

public partial class Shell {
    const string LocalModel="跟随本机 Codex";
    static string ModelName(string id)=>id==""?LocalModel:id;
    static string EffortName(string key)=>key switch{
        "none"=>"关闭","minimal"=>"极低","low"=>"低","medium"=>"中","high"=>"高","xhigh"=>"超高",
        "max"=>"最高","persistent"=>"持续思考",_=>"本机默认"};
    static string ProjectEffort(JsonNode p)=>p?["effort"]==null&&p.S("codex_model")==""?"medium":p.S("effort");
    string NextEffort(string role){
        var key=project?["role_efforts"].S(role);
        if(project?["effort"]==null&&project?["role_models"]?[role]!=null)return EffortName("");
        return EffortName(string.IsNullOrEmpty(key)?ProjectEffort(project):key);
    }
    string NextModel(string role){
        var id=project?["role_models"].S(role);
        return ModelName(string.IsNullOrEmpty(id)?project.S("codex_model"):id);
    }

    // Share an in-flight lookup across dialogs, without blocking edits or dispatch.
    Task<JsonNode> modelCatalog;
    sealed class ModelChoice {
        const string Manual="@manual";
        readonly ComboBox pick,level;
        readonly string role;
        bool filling;
        public string Effort=>level.Key();
        string[] Supported=[];
        JsonNode lastModel;
        string lastKey;
        public bool Compatible(string mainLevel){
            string key=role!=""&&Effort==""?mainLevel:Effort;
            return key is "" or "default"||Supported.Length==0||Supported.Contains(key);
        }
        public void SetLevels(JsonNode capabilities,string mainModel,string initial=null){
            string saved=initial??Effort;
            string effective=role!=""&&Value==""?mainModel:Value;
            var model=effective==""?capabilities?.AsObject().Select(p=>p.Value).FirstOrDefault(m=>m.B("primary")):capabilities?[effective];
            if(initial==null&&lastKey==effective&&ReferenceEquals(lastModel,model))return;
            lastModel=model;lastKey=effective;
            Supported=model.Keys("efforts");
            filling=true;
            level.Items.Clear();
            void Add(string key,string label)=>level.Items.Add(new ComboBoxItem{Tag=key,Content=label});
            Add("",role==""?"本机默认":"继承项目");
            if(role!="")Add("default","本机默认");
            string[] keys=Supported.Length==0?["low","medium","high","xhigh"]:Supported;
            foreach(var key in keys)Add(key,EffortName(key));
            if(saved is not ("" or "default")&&!keys.Contains(saved))Add(saved,EffortName(saved)+(Supported.Length==0?"":" · 需重选"));
            level.SelectedItem=level.Items.OfType<ComboBoxItem>().FirstOrDefault(x=>x.Tag as string==saved);
            level.ToolTip="思考强度"+(model.S("default")!=""?" · 模型建议 "+EffortName(model.S("default")):" · 未读取到模型档位");
            filling=false;
        }
        readonly TextBox input;
        readonly string inherit;
        public readonly FrameworkElement Widget;
        public string Value=>pick.Key()==Manual?input.Text.Trim():pick.Key();
        public bool IsOverride=>pick.Key()!="";
        public ModelChoice(string role,string value,string effort,Action changed){
            this.role=role;
            level=new ComboBox{Tag="effort:"+role,MinHeight=34,FontSize=13,Foreground=C(Ink),Width=117};
            inherit=role==""?LocalModel:"继承项目模型";
            pick=new ComboBox{Tag="model:"+role,MinHeight=34,FontSize=13,Foreground=C(Ink)};
            input=Input(value,1,128).Hint("只填写模型 ID，请勿输入密钥").Gap(8);
            input.Tag="manual:"+role;
            var custom=Row(Txt("模型 ID",12,Muted),input).Gap(0,6);
            Widget=V(Row(null,pick,H(role==""?Txt("思考强度",12,Muted).Gap(12,0,0):null,level.Gap(8))),custom);
            SetLevels(null,"",effort);
            void Show(){
                custom.Visibility=pick.Key()==Manual?Visibility.Visible:Visibility.Collapsed;
                pick.ToolTip=pick.Key()==Manual?"手动输入模型 ID":pick.Key()==""?inherit:pick.Key();
            }
            Populate([],value,false);
            Show();
            pick.SelectionChanged+=(_,_)=>{if(!filling){Show();changed();}};
            input.TextChanged+=(_,_)=>{if(!filling&&pick.Key()==Manual)changed();};
            level.SelectionChanged+=(_,_)=>{if(!filling)changed();};
        }
        void Populate(string[] ids,string key,bool loaded){
            void Add(string id,string label)=>pick.Items.Add(new ComboBoxItem{Tag=id,Content=label,ToolTip=label});
            pick.Items.Clear();
            Add("",inherit);
            foreach(var id in ids)Add(id,id);
            // A saved choice may be from another account or a custom provider.
            if(key!=""&&key!=Manual&&!ids.Contains(key))Add(key,key+(loaded?"  （未列出）":""));
            Add(Manual,"手动输入模型 ID…");
            pick.SelectedItem=pick.Items.OfType<ComboBoxItem>().First(x=>(string)x.Tag==key);
        }
        public void Update(string[] ids){filling=true;Populate(ids,pick.Key(),true);filling=false;}
        public bool Check(){
            if(pick.Key()!=Manual||Value!="")return true;
            input.BringIntoView();input.Focus();return false;
        }
    }

    sealed record ModelForm(FrameworkElement Widget,ModelChoice Main,Dictionary<string,ModelChoice> Roles,Func<bool> Valid){
        public Dictionary<string,string> Efforts()=>Roles.Where(x=>x.Value.Effort!="").ToDictionary(x=>x.Key,x=>x.Value.Effort);
        public Dictionary<string,string> Overrides()=>Roles.Where(x=>x.Value.IsOverride).ToDictionary(x=>x.Key,x=>x.Value.Value);
    }
    ModelForm ModelFields(JsonNode source=null,bool settings=false,bool editing=false){
        JsonNode capabilities=null;
        ModelChoice main=null;
        var roles=new Dictionary<string,ModelChoice>();
        var header=Txt("",13,Ink,true);
        var panel=new Expander{Header=header,IsExpanded=editing};
        void Count(){
            main.SetLevels(capabilities,main.Value);
            foreach(var choice in roles.Values)choice.SetLevels(capabilities,main.Value);
            int n=roles.Values.Count(x=>x.IsOverride||x.Effort!="");
            header.Text="按岗位指定模型与思考强度"+(n==0?"":"    ·    已指定 "+n+" 个岗位");
        }
        main=new ModelChoice("",(source??meta).S("codex_model"),ProjectEffort(source??meta),Count);
        if(!settings){
            var group=V();
            var assigned=editing?source.A("nodes").Select(n=>n.S("role")).ToArray():[];
            var order=new[]{"lead","review"}.Concat(roleIds).OrderByDescending(k=>assigned.Contains(k)||source?["role_models"]?[k]!=null||source?["role_efforts"]?[k]!=null);
            foreach(string k in order){
                if(assigned.Length>1&&!assigned.Contains(k)&&source?["role_models"]?[k]==null&&source?["role_efforts"]?[k]==null)continue;
                var effort=source?["effort"]==null&&source?["role_models"]?[k]!=null?"default":source?["role_efforts"].S(k)??"";
                var choice=new ModelChoice(k,source?["role_models"].S(k)??"",effort,Count);
                roles.Add(k,choice);
                var who=H(Ui.Icon(RoleIcon(k),16,Wine).Gap(0,0,9),Txt(Role(k),13)).Wide(164);
                group.Put(Row(who,choice.Widget).Gap(0,8));
            }
            panel.Content=group;
            Count();
        }
        var status=Txt("",12,Muted,false,true);
        Button refresh=null;
        refresh=Btn("刷新列表",()=>_=Load(true),"refresh-cw","bare").Gap(6);
        var title=Txt(settings?"新项目默认模型":"项目模型",13,Ink,true).Wide(settings?117:90);
        var row=Row(title,main.Widget,refresh);
        var body=V(row,status.Gap(0,6),settings?null:panel.Gap(0,6));
        async Task Load(bool force){
            refresh.IsEnabled=false;
            status.Text="正在读取本机 Codex 的模型列表…";
            status.Foreground=C(Muted);
            if(modelCatalog==null||force&&modelCatalog.IsCompleted)modelCatalog=engine.Call("models");
            var lookup=modelCatalog;
            try{
                var data=await lookup;
                var ids=data.Keys("models");
                if(ids.Length==0){
                    if(modelCatalog==lookup)modelCatalog=null;
                    status.Foreground=C(Wine);
                    status.Text=data.S("error");
                    return;
                }
                capabilities=data["capabilities"];
                main.Update(ids);
                foreach(var choice in roles.Values)choice.Update(ids);
                Count();
                status.Text=$"本机 Codex 列出 {ids.Length} 个模型。"+(settings?"更改仅对新项目生效。":"未单独设置的岗位继承项目模型和强度。");
            }catch(Exception){
                if(modelCatalog==lookup)modelCatalog=null;
                status.Foreground=C(Wine);
                status.Text="暂时无法读取列表，可手动输入模型 ID 或保留原设置。";
            }finally{refresh.IsEnabled=true;}
        }
        _=Load(false);
        bool Valid(){
            if(!main.Check()){Notice("请填写模型 ID，或选择跟随本机 Codex。");return false;}
            if(!main.Compatible("")){Notice("项目模型不支持该思考强度，请重新选择。");return false;}
            foreach(var (role,choice) in roles){
                if(!choice.Compatible(main.Effort)){
                    panel.IsExpanded=true;choice.Widget.BringIntoView();
                    Notice(Role(role)+"的模型不支持当前强度，请为该岗位选择其他档位或本机默认。");return false;
                }
                if(choice.Check())continue;
                panel.IsExpanded=true;
                Notice("请填写"+Role(role)+"的模型 ID，或选择继承项目模型。");
                return false;
            }
            return true;
        }
        return new(body,main,roles,Valid);
    }

    FrameworkElement ModelSummary(){
        var summary=V(Label("项目模型与思考强度"),Desc(ModelName(project.S("codex_model"))+"    ·    "+EffortName(ProjectEffort(project))));
        foreach(var role in project.Map("role_models").Concat(project.Map("role_efforts")).Select(x=>x.Key).Distinct())
            summary.Put(Txt(Role(role)+"    ·    "+NextModel(role)+"    ·    "+NextEffort(role),13,Muted,false,true).Gap(0,3));
        return summary;
    }
    void ProjectModels(){
        if(IsRunning||project.S("status")=="done"){
            Dialog("模型设置",V(Desc(IsRunning?"暂停项目并等待任务停止后，即可切换模型。":"项目已验收。可复制项目配置后更换模型。"),ModelSummary()));
            return;
        }
        var form=ModelFields(project,editing:true);
        var id=pid;var rev=revision;
        Dialog("模型设置",V(Desc("更改从下一次执行生效。已完成的任务保留原记录，重试或退回时使用新设置。"),
            Rule().Gap(0,10,0,16),form.Widget),"保存模型",()=>{
                if(!form.Valid())return;
                Run(async()=>{
                    await engine.Call("action",new{op="models",id,rev,codex_model=form.Main.Value,role_models=form.Overrides(),effort=form.Main.Effort,role_efforts=form.Efforts()});
                    Dismiss();await Refresh(true,id);Notice("项目模型已保存。");
                });
            },716);
    }
}
