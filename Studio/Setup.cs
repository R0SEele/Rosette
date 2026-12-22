using Microsoft.Win32;

namespace Rosette;

public partial class Shell {
    bool Installed=>File.Exists(Path.Combine(root,"installed.flag"));
    string DataFolder=>test!=null?Path.Combine(test,"state"):
        Installed?Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Rosette","data"):Path.Combine(root,"data");
    string WelcomeMarker=>Path.Combine(DataFolder,"welcome.done");
    string AutoMarker=>Path.Combine(DataFolder,"update.enabled");
    TaskCompletionSource<bool> migrationChoice;

    internal static void CopyLegacy(string source,string destination){
        if(Directory.Exists(destination))throw new IOException("已有数据，已停止导入。");
        var old=Path.Combine(source,"Rosette.sqlite3");
        if(!File.Exists(old)||File.Exists(old+"-journal")||File.Exists(old+"-wal"))
            throw new IOException("请退出旧版 Rosette 并选择包含 Rosette.sqlite3 的 data 文件夹。");
        var temp=destination+"-import-"+Guid.NewGuid().ToString("N");
        using var original=File.Open(old,FileMode.Open,FileAccess.Read,FileShare.Read);
        Span<byte> header=stackalloc byte[16];
        if(original.Read(header)!=16||!header.SequenceEqual("SQLite format 3\0"u8))throw new IOException("数据库文件格式无效。");
        original.Position=0;
        Directory.CreateDirectory(temp);
        try{
            using(var file=File.Create(Path.Combine(temp,"Rosette.sqlite3")))original.CopyTo(file);
            foreach(string name in new[]{"desktop.json","display.json","companions.json"}){
                var from=Path.Combine(source,name);
                if(!File.Exists(from))continue;
                var value=JsonNode.Parse(File.ReadAllText(from)) as JsonObject;
                if(value==null||name=="desktop.json"&&(value["custom"] is not JsonObject||value["devices"] is not JsonObject))
                    throw new IOException("旧版设置格式不正确。");
                File.Copy(from,Path.Combine(temp,name));
            }
            if(File.Exists(Path.Combine(source,"update.enabled")))File.WriteAllText(Path.Combine(temp,"update.enabled"),"1");
            Directory.Move(temp,destination);
        }finally{
            if(Directory.Exists(temp)){
                foreach(string file in new[]{"desktop.json","display.json","companions.json","Rosette.sqlite3","update.enabled"})File.Delete(Path.Combine(temp,file));
                Directory.Delete(temp);
            }
        }
    }
    async Task<bool> ChooseMigration(){
        var result=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        migrationChoice=result;
        Dialog("欢迎使用 Rosette "+VersionText,V(H(Mark(46),Txt("墨玫工程工作台",20,Ink,true).Gap(14)),
            Label("首次安装"),Desc("已经用过便携版？退出旧版后，选择旧程序旁的 data 文件夹。这里只复制项目数据库、设备与显示设置，原数据和工作区都将保留。"),
            Btn("从便携版导入数据",()=>{
                var picker=new OpenFolderDialog{Title="选择原 Rosette 目录中的 data 文件夹"};
                if(picker.ShowDialog(this)!=true)return;
                Run(async()=>{
                    var from=picker.FolderName;var dest=DataFolder;
                    await Task.Run(()=>CopyLegacy(from,dest));result.TrySetResult(true);
                });
            },"folder-open").Gap(0,10),Label("新数据位置"),Mono(DataFolder)),
            "全新使用",()=>result.TrySetResult(true),580,"arrow-right");
        var proceed=await result.Task;
        migrationChoice=null;Dismiss();
        if(!proceed){Close();return false;}
        return true;
    }
    CheckBox BackgroundOption(CheckBox auto){
        var box=Check("后台下载，正常退出后自动安装",CanApply&&File.Exists(BackgroundMarker));
        box.IsEnabled=CanApply&&auto.IsChecked==true;
        auto.Checked+=(_,_)=>box.IsEnabled=CanApply;
        auto.Unchecked+=(_,_)=>{box.IsChecked=false;box.IsEnabled=false;};
        if(!CanApply)box.ToolTip="请在安装版或完整解压的新版便携包中使用。";
        return box;
    }
    void Welcome(){
        var auto=Check("自动检查 GitHub 发布的新版本",File.Exists(AutoMarker));
        var background=BackgroundOption(auto);
        var path=RootPicker(meta.S("root"));
        var cli=Txt(meta.S("cli")==""?"未检测到 Codex CLI":meta.S("cli"),14,meta.S("cli")==""?Wine:Green,true);
        var guide=V(H(Mark(44),V(Txt("准备好你的工程环境",19,Ink,true),Desc("Rosette  "+VersionText+"   ·   Windows x64")).Gap(14)),
            Rule().Gap(0,15),Label("本机执行服务"),Row(null,cli,Btn("重新检测",()=>Run(async()=>{
                meta=await engine.Call("rescan_cli");modelCatalog=null;cli.Text=meta.S("cli")==""?"未检测到 Codex CLI":meta.S("cli");
                cli.Foreground=C(meta.S("cli")==""?Wine:Green);Sidebar();
            }),"refresh-cw")),Desc("请在本机安装并登录 Codex CLI。检测仅检查程序版本，实际规划和执行会使用你的账户额度。"),
            Label("默认产品工作区（可稍后设置）"),path.widget,Desc("每个产品使用独立文件夹。专业软件可在「软件支持」中扫描或手动添加。"),
            Rule().Gap(0,15),auto.Gap(0,16),background.Gap(0,9),Desc("启动时及每 12 小时检查一次。仅开启检查时会先提醒，后台更新可暂停。"),
            Label("本机数据位置"),Mono(DataFolder));
        Dialog("启动向导",guide,"完成设置",()=>Run(async()=>{
            if(path.field.Text!=""&&path.field.Text!=meta.S("root")){
                meta=await engine.Call("workspace",new{root=path.field.Text,modules=meta["modules"]});
                draftRoot=meta.S("root");
            }
            EnableChecks(auto.IsChecked==true,background.IsChecked==true);
            File.WriteAllText(WelcomeMarker,VersionText);
            Dismiss();Render();Notice("设置已保存，可从左下角再次打开启动向导。");
        }),626);
    }
}
