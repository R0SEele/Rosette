namespace Rosette;

public partial class Shell {
    static bool Connected(JsonNode d)=>d.S("state") is "verified" or "present" or "reachable";
    static string DeviceStatus(string s)=>s switch{
        "verified"=>"已验证登录","present"=>"接口在线","reachable"=>"SSH 可达","missing"=>"接口离线",
        "checking"=>"正在检测","offline"=>"无法连接",_=>"状态未知"
    };
    long deviceVer;
    async Task DevicesUpdate(bool force,object change=null){
        string dir=workspace;long stamp=++deviceVer;
        if(!force&&change==null&&dir==deviceRoot&&page!="devices"&&deviceInfo.A("devices").Count==0)return;
        var data=await engine.Call("devices",change??new{root=dir,force});
        if(dir!=workspace||deviceVer!=stamp)return;
        // Poll timestamps are not displayed. A successful SSH check, by itself,
        // must not reset the device list or the user's scroll position.
        foreach(var host in data.A("devices"))host.AsObject().Remove("checked");
        bool update=dir!=deviceRoot||!JsonNode.DeepEquals(deviceInfo,data);
        deviceRoot=dir;deviceInfo=data;
        if(change!=null)Dismiss();
        if(update)UpdateDeviceCount();
        if(page=="devices"&&(update||change!=null)&&!Modal)RefreshPage(Devices());
    }
    void AddHost(){
        var name=Input("",1,60);var address=Input("",1,245);var port=Input("22",1,5);var user=Input("",1,50);
        Dialog("添加 SSH 主控",V(Label("设备名称"),name,Label("主机名或 IP 地址"),address,Label("端口"),port,Label("登录用户"),user,
            Desc("登记后会检测 SSH 服务是否可达。登录使用 Windows OpenSSH，密码不存入项目。首次登录请核对主机指纹。").Gap(0,14)),
            "登记主控",()=>Run(()=>DevicesUpdate(true,new{root=workspace,kind="ssh",add=true,name=name.Text,host=address.Text,user=user.Text,port=port.Text})),520);
    }
    void AddBoard(JsonNode usb){
        var name=Input(usb.S("label"),1,60);
        var family=Select(Families(),"other");
        Dialog("绑定开发板",V(Mono(usb.S("model")+"    "+usb.S("port")),Label("名称"),name,Label("系列或用途"),family,Desc("绑定当前接口。在线状态仅表示系统能识别接口。").Gap(0,13)),
            "绑定接口",()=>Run(()=>DevicesUpdate(true,new{root=workspace,kind="usb",add=true,key=usb.S("key"),name=name.Text,platform=family.Key()})),520);
    }
    void SSH(JsonNode d,bool terminal=false,bool health=false,bool moba=false)=>Run(async()=>{
        var r=await engine.Call("devices",new{root=workspace,connect=d.S("id"),terminal,health,moba});
        await DevicesUpdate(false);Info(d.S("name"),r.S("message"));
    });
    bool showAll;
    FrameworkElement Devices(){
        var info=workspace==deviceRoot?deviceInfo:null;
        if(info==null)_=LoadDevices();
        var hosts=info.A("devices");
        var p=V(PageHead("设备连接",workspace==""?"本机登记表    ·    尚未指定工作区":workspace,
            H(Btn("刷新",()=>Run(()=>DevicesUpdate(true)),"refresh-cw"),Btn("添加 SSH 主控",AddHost,"plus","primary").Gap(8))),
            Txt("已登记设备    "+hosts.Count(Connected)+" / "+hosts.Count+" 在线",15,Ink,true));
        if(hosts.Count==0)p.Put(Empty(info==null?"正在读取设备…":"尚未登记主控或开发板","可添加网络主控，或从下方绑定 USB 与串口设备。").Gap(0,13));
        foreach(var d in hosts){
            var ssh=d.S("kind")=="ssh";
            var actions=Wrap();
            if(ssh)actions.Put(Btn("验证登录",()=>SSH(d),"shield-check").Gap(0,0,6),Btn("系统状态",()=>SSH(d,false,true),"activity").Gap(0,0,6),Btn("打开终端",()=>SSH(d,true),"square-terminal"));
            if(ssh&&meta["tools"]["moba"].S("path")!="")actions.Put(Btn("MobaXterm",()=>SSH(d,true,false,true),"arrow-up-right").Gap(6));
            var remove=Btn("解绑",()=>Ask("解除绑定？","移除「"+d.S("name")+"」的登记信息，设备本身不会被修改。","解除绑定",()=>Run(()=>DevicesUpdate(true,new{root=workspace,remove=d.S("id")})),true),"x","bare");
            p.Put(Box(V(Row(Ui.Icon(ssh?"server":"cable",19,Wine).Gap(0,0,10),Txt(d.S("name"),15,Ink,true),
                H(Ui.Tag(DeviceStatus(d.S("state")),Connected(d)),remove)),Desc(ssh?d.S("user")+"@"+d.S("host")+"  ·  "+d.S("port")+"\n"+d.S("summary"):Join([Family(d.S("platform")),d.S("label"),d.S("port")])),actions),Card,13,10,Line).Gap(0,11));
        }
        var all=Check("显示全部 USB 接口",showAll);
        all.Click+=(_,_)=>{showAll=all.IsChecked==true;RefreshPage(Devices());};
        p.Put(Row(null,Txt("本机可绑定接口",15,Ink,true),all).Gap(0,28,0,8),Desc("在线仅表示 Windows 识别到接口，或主机的 SSH 服务可达。登录验证和系统读取由你手动发起。"));
        var candidates=info.A("usb").Where(u=>(showAll||u.B("known"))&&!hosts.Any(d=>d.S("key")==u.S("key"))).ToList();
        if(!string.IsNullOrWhiteSpace(info.S("error")))p.Put(Desc(info.S("error")));
        else if(candidates.Count==0)p.Put(Desc("没有检测到可绑定的开发接口。"));
        foreach(var u in candidates)p.Put(ListItem("cable",u.S("label"),Join([u.S("model"),u.S("port")]),Btn("绑定",()=>AddBoard(u),"plus")));
        return p;
    }
    async Task LoadDevices(){try{await DevicesUpdate(false);}catch(Exception e){Notice(e.Message);}}
    Dictionary<string,bool> skillEdits=new();
    bool? autoEdit;
    void ClearSkillEdits(){skillEdits.Clear();autoEdit=null;}
    Task skillLoading=Task.CompletedTask;
    FrameworkElement Skills(){
        var box=V(PageHead("项目技能",project.S("title")),Desc("正在核对技能来源和版本…"));
        skillLoading=FillSkills(box,pid,revision);
        return box;
    }
    async Task FillSkills(StackPanel box,string key,int rev){
        try{
            var report=await engine.Call("skills",new{id=key});
            if(key!=pid||page!="skills"||rev!=revision&&!IsRunning)return;
            var auto=Check("派工前自动安装所选技能",autoEdit??report.B("auto"));
            auto.Click+=(_,_)=>autoEdit=auto.IsChecked;
            var choices=new Dictionary<string,CheckBox>();
            void Save(bool install)=>Run(async()=>{
                Notice(install?"正在核对并安装技能…":"正在保存…");
                var r=await engine.Call("skill_setup",new{id=key,rev,choices=choices.ToDictionary(k=>k.Key,k=>k.Value.IsChecked==true),auto=auto.IsChecked==true,install});
                ClearSkillEdits();await Refresh();Notice(r.S("message"));
            });
            box.Children.Clear();
            auto.IsEnabled=!IsRunning;
            box.Put(PageHead("项目技能",project.S("title"),IsRunning?Ui.Tag("暂停后可调整"):H(Btn("保存选择",()=>Save(false),"check"),Btn("安装并分配",()=>Save(true),"download","primary").Gap(8))),
                Box(V(auto,Desc("项目技能保存在工作区的 .agents/skills 目录。本机已有技能可直接使用，在线技能需联网下载。"),
                Mono(report.S("error")==""?report.S("workspace"):report.S("error"))),Paper,14,9,Line).Gap(0,0,0,9));
            foreach(var s in report.A("items")){
                var id=s.S("id");var c=Check(s.S("title"),skillEdits.GetValueOrDefault(id,s.B("enabled")));
                choices[id]=c;c.IsEnabled=!IsRunning;c.Click+=(_,_)=>skillEdits[id]=c.IsChecked==true;
                var source=s.S("source") switch{"builtin"=>"内置","local"=>"本机","official"=>"官方在线",_=>"工作区"};
                var status=s.B("assigned")?"已分配":s.S("status") switch{"installed"=>"已安装","available"=>"本机可用","conflict"=>"版本冲突",_=>"待安装"};
                box.Put(Row(null,V(c,Txt(source+"    /    "+id+"    ·    "+Roles(s),12,Muted,false,true).Gap(23),
                    Desc(s.S("reason")).Gap(23,5)),Ui.Tag(status,status is "已安装" or "本机可用" or "已分配")).Gap(0,10,0,12),Rule());
            }
        }catch(Exception ex){box.Put(Desc(ex.Message));if(test!=null)throw;}
    }
}
