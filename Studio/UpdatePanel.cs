using System.Diagnostics;
using Microsoft.Win32;

namespace Rosette;

public partial class Shell {
    void OpenUpdate(){
        if(download!=null||ready!=null||paused&&plan!=null)UpdateDialog();
        else Run(()=>CheckUpdates(true));
    }
    async Task CheckUpdates(bool manual){
        if(checking||exiting||download!=null||ready!=null)return;
        checking=true;
        try{
            using var timeout=CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
            timeout.CancelAfter(TimeSpan.FromSeconds(12));
            var data=await LatestRelease(timeout.Token);
            if(exiting||!manual&&!File.Exists(AutoMarker))return;
            plan=null;
            paused=false;
            downloaded=0;
            ShowOffer(NewVersion(data));
            if(offered==null){if(manual)Notice("当前已是最新正式版。");return;}
            try{plan=SelectUpdate(data,CanApply);}
            catch(InvalidDataException ex){
                if(manual)Dialog("Rosette "+offered.ToString(3),V(Desc(ex.Message),Btn("查看发布页",Releases,"arrow-up-right")));
                return;
            }
            if(File.Exists(PauseMarker)&&File.ReadAllText(PauseMarker)==offered.ToString(3)){
                paused=true;
                SetUpdate("更新已暂停，进度已保留。");
            }
            if(manual)UpdateDialog();
            else if(!paused&&File.Exists(BackgroundMarker)&&plan.Primary.Kind!=PackageKind.Setup)StartUpdate();
        }catch(Exception ex){
            if(exiting)return;
            SetUpdate("检查未成功，请核对网络和发布页权限。");
            if(manual)Dialog("暂时无法检查更新",V(Desc(ex.Message),Btn("查看发布页",Releases,"arrow-up-right")));
        }finally{checking=false;}
    }
    void UpdateDialog(){
        var asset=plan.Primary;
        string type=asset.Kind switch{PackageKind.Delta=>"增量包",PackageKind.Portable=>"完整更新包",_=>"安装程序"};
        livePanel=V();
        transferText=Txt(updateStatus,14,Ink,true,true);
        updateBar=new ProgressBar{Maximum=100,Value=downloaded,Height=6,Foreground=C(Wine),Background=C(Line),
            BorderThickness=new Thickness(0)};
        Dialog($"Rosette {VersionText} → {asset.Version.ToString(3)}",V(
            Desc(plan.Notes),Label(type+"   ·   "+TransferProgress.Size(asset.Size)+"   ·   GitHub"),
            Desc(asset.Kind==PackageKind.Setup?"此目录不支持原位升级。下载后另存安装程序，退出后手动安装。":
                 asset.Kind==PackageKind.Delta?$"优先复用本地文件。版本不匹配时改用 {TransferProgress.Size(plan.Full.Size)} 完整包。验证通过后在正常退出时安装。":
                 "后台下载并校验，正常退出后安装。保留工作区和个人设置。"),
            Box(V(transferText,updateBar.Gap(0,11),livePanel),Paper,14,9,Line).Gap(0,12,0,9),
            Btn("查看发布页",Releases,"arrow-up-right","bare")),width:555);
        RefreshTransferActions();
    }
    void RefreshTransferActions(){
        if(livePanel==null||!Modal)return;
        livePanel.Children.Clear();
        var actions=Wrap().Gap(0,10);
        livePanel.Put(actions);
        if(download!=null){
            actions.Put(Btn("暂停下载",PauseUpdate),Btn("在后台继续",Dismiss,"","primary").Gap(8));
        }else if(ready?.Kind==PackageKind.Setup){
            actions.Put(Btn("另存安装程序",SaveSetup,"download","primary"));
        }else if(ready!=null){
            actions.Put(Btn(applyOnExit?"暂不安装":"退出时安装",()=>{
                applyOnExit=!applyOnExit;
                SetUpdate(applyOnExit?"更新已验证，正常退出后安装。":"本次退出不安装，已保留更新包。");
                RefreshTransferActions();
            }),Btn("退出并安装",()=>{applyOnExit=true;Close();},"download","primary").Gap(8));
        }else{
            actions.Put(Btn(paused?"继续下载":"后台下载",StartUpdate,"download","primary"));
        }
    }
    void SaveSetup(){
        var save=new SaveFileDialog{Filter="Windows 安装程序|*.exe",FileName="Rosette-Setup.exe"};
        if(save.ShowDialog(this)!=true)return;
        var path=readyPath;
        Run(async()=>{
            await Task.Run(()=>File.Copy(path,save.FileName,false));
            SetUpdate("请退出后运行安装程序。\n"+save.FileName);
        });
    }
    void PauseUpdate(){
        if(download==null)return;
        download.Cancel();
        try{File.WriteAllText(PauseMarker,plan.Primary.Version.ToString(3));}catch(Exception e) when(e is IOException or UnauthorizedAccessException){}
    }
    void StartUpdate(){
        if(exiting||download!=null||ready!=null)return;
        paused=false;
        download=CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
        SetUpdate("正在准备下载…");
        RefreshTransferActions();
        transferTask=DownloadUpdate(download);
    }
    async Task DownloadUpdate(CancellationTokenSource session){
        var token=session.Token;
        try{
            Directory.CreateDirectory(UpdateCache);
            File.Delete(PauseMarker);
            var asset=plan.Primary;
            while(true){
                var current=asset;
                var progress=new Progress<TransferProgress>(p=>{
                    if(download!=session||exiting||current!=plan.Primary)return;
                    downloaded=p.Percent;
                    SetUpdate(p.Summary(),"更新中  "+downloaded+"%");
                });
                var path=await Task.Run(()=>transfer.Fetch(current,UpdateCache,progress,token),token);
                token.ThrowIfCancellationRequested();
                if(asset.Kind!=PackageKind.Setup){
                    SetUpdate("正在核对程序文件…");
                    if(!await VerifyPackage(asset,path,token)){
                        if(asset.Kind!=PackageKind.Delta)throw new InvalidDataException("完整更新包核对失败，已保留原程序。");
                        asset=plan.Full;
                        downloaded=0;
                        plan=plan with{Primary=asset};
                        SetUpdate("本地版本不匹配，正在改用完整更新包。");
                        if(livePanel?.IsLoaded==true)UpdateDialog();
                        continue;
                    }
                }
                token.ThrowIfCancellationRequested();
                readyPath=path;
                ready=asset;
                downloaded=100;
                applyOnExit=asset.Kind!=PackageKind.Setup;
                SetUpdate(applyOnExit?"更新已验证，正常退出后安装。":"安装包已验证，可以另存。");
                if(!Modal)Notice(updateStatus);
                break;
            }
        }catch(OperationCanceledException) when(token.IsCancellationRequested){
            paused=true;SetUpdate("已暂停，下载进度已保留。");
        }catch(Exception ex){
            paused=true;SetUpdate("更新未完成。"+Brief(ex.Message,150));
            if(!Modal&&!exiting)Notice("更新未完成，点击左下角可继续。");
        }finally{
            session.Dispose();download=null;
            if(!exiting){SetUpdate(updateStatus);RefreshTransferActions();}
        }
    }
    ProcessStartInfo Helper(string engine,string action,ReleaseInfo asset,string path){
        var start=new ProcessStartInfo(Path.Combine(engine,"runtime","python.exe")){
            WorkingDirectory=engine,UseShellExecute=false,CreateNoWindow=true
        };
        foreach(string arg in new[]{"-I","-B","updater.py",action,root,path,asset.Sha,asset.Version.ToString(3)})
            start.ArgumentList.Add(arg);
        if(action=="apply")start.ArgumentList.Add(Environment.ProcessId.ToString());
        return start;
    }
    async Task<bool> VerifyPackage(ReleaseInfo asset,string path,CancellationToken cancel){
        using var worker=Process.Start(Helper(Path.Combine(root,"Engine"),"verify",asset,path));
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(cancel);
        timeout.CancelAfter(TimeSpan.FromMinutes(2));
        try{await worker.WaitForExitAsync(timeout.Token);}
        catch(OperationCanceledException){if(!worker.HasExited)worker.Kill(true);throw;}
        return worker.ExitCode==0;
    }
    void StartInstaller(){
        if(!applyOnExit||ready==null||ready.Kind==PackageKind.Setup||test!=null||!CanApply)return;
        // The helper has its own interpreter so it can also replace Python runtime files.
        var engine=Path.Combine(UpdateCache,"helper-"+Guid.NewGuid().ToString("N"));
        var runtime=Path.Combine(engine,"runtime");
        Directory.CreateDirectory(runtime);
        foreach(var file in Directory.GetFiles(Path.Combine(root,"Engine","runtime")))
            File.Copy(file,Path.Combine(runtime,Path.GetFileName(file)));
        File.Copy(Path.Combine(root,"Engine","updater.py"),Path.Combine(engine,"updater.py"));
        using var worker=Process.Start(Helper(engine,"apply",ready,readyPath));
    }
    void ReadUpdateResult(){
        var file=Path.Combine(UpdateCache,"result.txt");
        try{
            if(!File.Exists(file))return;
            string message=File.ReadAllText(file);
            if(message.StartsWith("更新未完成"))File.Delete(BackgroundMarker);
            File.Delete(file);
            SetUpdate(message);Notice(message);
            foreach(string path in Directory.GetDirectories(UpdateCache,"helper-*")){
                var dir=new DirectoryInfo(path);
                if(Guid.TryParseExact(dir.Name[7..],"N",out _)&&!dir.Attributes.HasFlag(FileAttributes.ReparsePoint))
                    dir.Delete(true);
            }
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){}
    }
}
