using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using Microsoft.Win32;

namespace Rosette;

public partial class Shell {
    static readonly Version CurrentVersion=typeof(Shell).Assembly.GetName().Version;
    static string VersionText=>CurrentVersion.ToString(3);
    const string Repo="https://github.com/R0SEele/Rosette";
    const string Latest="https://api.github.com/repos/R0SEele/Rosette/releases/latest";
    static readonly HttpClient client=new(){Timeout=TimeSpan.FromMinutes(8)};
    internal record ReleaseInfo(Version Version,string Url,string Sha,long Size);
    readonly DispatcherTimer updateTimer=new(){Interval=TimeSpan.FromHours(12)};
    Version offered;
    string updateStatus="启动后及每 12 小时检查公开正式版。仅在确认后下载。";
    TextBlock updateInfo;
    void EnableChecks(bool enabled){
        if(enabled)File.WriteAllText(AutoMarker,"1");
        else File.Delete(AutoMarker);
        ScheduleChecks();
    }
    void ScheduleChecks(){
        if(!File.Exists(AutoMarker)){updateTimer.Stop();return;}
        if(updateTimer.IsEnabled||test!=null)return;
        updateTimer.Start();
        _=CheckUpdates(false);
    }
    void ShowOffer(Version version){
        var changed=offered!=version;
        offered=version;
        updateStatus=DateTime.Now.ToString("MM/dd HH:mm")+(version==null?" 已是最新正式版。":" 发现新版本 "+version.ToString(3));
        if(updateInfo!=null)updateInfo.Text=updateStatus;
        if(!changed)return;
        Sidebar();
        if(version!=null&&!Modal)Notice("发现 Rosette "+version.ToString(3)+"，可从左下角查看。");
    }
    internal static Version NewVersion(JsonNode data){
        var tag=data.S("tag_name");
        if(data.B("prerelease")||data.B("draft")||!tag.StartsWith('v')||!Version.TryParse(tag[1..],out var version))
            throw new InvalidDataException("没有可用的正式版本。");
        version=new Version(version.Major,version.Minor,Math.Max(0,version.Build),Math.Max(0,version.Revision));
        return version>CurrentVersion?version:null;
    }
    internal static ReleaseInfo ParseRelease(JsonNode data){
        var version=NewVersion(data);
        if(version==null)return null;
        var tag=data.S("tag_name");
        var url=Repo+"/releases/download/"+tag+"/Rosette-Setup.exe";
        var file=data.A("assets").FirstOrDefault(a=>a.S("browser_download_url")==url&&a.S("name")=="Rosette-Setup.exe");
        var digest=file.S("digest");
        if(!digest.StartsWith("sha256:")||digest.Length!=71||!digest[7..].All(Uri.IsHexDigit)||
            !long.TryParse(file.S("size"),out var size)||size<=0||size>400_000_000)
            throw new InvalidDataException("新版尚未提供可核对的安装包，请查看发布页。");
        return new(version,url,digest[7..],size);
    }
    static HttpRequestMessage Get(string url){
        var req=new HttpRequestMessage(HttpMethod.Get,url);
        req.Headers.UserAgent.ParseAdd("Rosette-Desktop/"+VersionText);
        return req;
    }
    static string ReleaseSummary(JsonNode data){
        var summary=data.S("body").Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries)
            .FirstOrDefault(s=>!s.StartsWith('#'));
        return summary==null?"可在版本历史中查看本次更新。":Brief(summary,180);
    }
    internal static JsonNode ReleasePage(string url){
        const string prefix=Repo+"/releases/tag/";
        if(url==null||!url.StartsWith(prefix,StringComparison.Ordinal))
            throw new InvalidDataException("无法确认最新发布页，请稍后重试。");
        var tag=url[prefix.Length..];
        if(!System.Text.RegularExpressions.Regex.IsMatch(tag,@"\Av[0-9]+\.[0-9]+(?:\.[0-9]+)?\z"))
            throw new InvalidDataException("最新发布页缺少正式版本号。");
        // A release page can only advertise a version. Downloads still require the API digest.
        return new JsonObject{["tag_name"]=tag};
    }
    static async Task<JsonNode> LatestRelease(CancellationToken token){
        using var request=Get(Latest);
        using var response=await client.SendAsync(request,token);
        if(response.StatusCode is HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests){
            using var page=Get(Repo+"/releases/latest");
            using var result=await client.SendAsync(page,HttpCompletionOption.ResponseHeadersRead,token);
            result.EnsureSuccessStatusCode();
            return ReleasePage(result.RequestMessage.RequestUri.AbsoluteUri);
        }
        if(response.StatusCode==HttpStatusCode.NotFound)throw new InvalidOperationException("尚无公开版本，或仓库需要登录。可在浏览器中查看发布页。");
        response.EnsureSuccessStatusCode();
        return JsonNode.Parse(await response.Content.ReadAsStringAsync(token));
    }
    void Releases()=>Process.Start(new ProcessStartInfo(Repo+"/releases"){UseShellExecute=true});
    async Task CheckUpdates(bool manual){
        try{
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(12));
            var data=await LatestRelease(timeout.Token);
            if(exiting||!manual&&!File.Exists(AutoMarker))return;
            ShowOffer(NewVersion(data));
            if(!manual)return;
            if(offered==null){Notice("当前已是最新正式版。");return;}
            ReleaseInfo next;
            try{next=ParseRelease(data);}
            catch(InvalidDataException ex){
                Dialog("Rosette "+offered.ToString(3),V(Desc(ex.Message),Btn("查看发布页",Releases,"arrow-up-right")));
                return;
            }
            Dialog("Rosette "+VersionText+" → "+next.Version.ToString(3),V(
                Desc(ReleaseSummary(data)),Desc("安装包来自 GitHub Releases，约 "+(next.Size/1048576)+" MB。下载后会核对 SHA-256。退出 Rosette 后打开安装包升级。"),
                Desc(Installed?"沿用原安装位置即可升级，保留个人设置和项目。":"当前为便携版。首次安装时请选择导入旧 data 文件夹。"),
                Btn("查看发布页",Releases,"arrow-up-right")),"下载更新",()=>Run(async()=>{
                    var save=new SaveFileDialog{Filter="Windows 安装程序|*.exe",FileName="Rosette-Setup.exe",OverwritePrompt=true};
                    if(save.ShowDialog(this)!=true)return;
                    if(File.Exists(save.FileName)){Notice("请另选文件名，已有文件将保留。");return;}
                    var progress=Txt("正在下载…",14,Ink,true);
                    Dialog("更新 Rosette",progress);
                    Sheet.Child.IsEnabled=false;
                    try{
                        await DownloadUpdate(next,progress,save.FileName);
                        Dialog("安装包已验证",V(Mono(save.FileName),Desc("请在任务结束后退出 Rosette，再打开这个安装包。")));
                    }catch{Dismiss();throw;}
                }),545,"download");
        }catch(Exception ex){
            if(exiting)return;
            updateStatus=DateTime.Now.ToString("MM/dd HH:mm")+" 检查未成功，请核对网络和发布页权限。";
            if(updateInfo!=null)updateInfo.Text=updateStatus;
            if(manual)Dialog("暂时无法检查更新",V(Desc(ex.Message),Btn("查看发布页",Releases,"arrow-up-right")));
        }
    }
    internal static async Task DownloadUpdate(ReleaseInfo release,TextBlock progress,string target){
        var part=target+"."+Guid.NewGuid().ToString("N")+".part";
        try{
            using var timeout=new CancellationTokenSource(TimeSpan.FromMinutes(8));
            using var request=Get(release.Url);
            using var response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,timeout.Token);
            response.EnsureSuccessStatusCode();
            await using var stream=await response.Content.ReadAsStreamAsync(timeout.Token);
            await using(var file=File.Open(part,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)){
                byte[] buf=new byte[131072];int n;int last=-1;
                while((n=await stream.ReadAsync(buf,timeout.Token))!=0){
                    if(file.Length+n>release.Size)throw new InvalidDataException("安装包大小异常。");
                    await file.WriteAsync(buf.AsMemory(0,n),timeout.Token);
                    int percent=(int)(100*file.Length/release.Size);
                    if(percent!=last){last=percent;progress.Text="正在下载   "+percent+"%";}
                }
                file.Position=0;
                var hash=Convert.ToHexString(await SHA256.HashDataAsync(file,timeout.Token));
                if(file.Length!=release.Size||!hash.Equals(release.Sha,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("安装包校验失败，已取消更新。");
            }
            File.Move(part,target);
        }finally{File.Delete(part);}
    }
}
