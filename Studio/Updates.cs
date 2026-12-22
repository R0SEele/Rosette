using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;

namespace Rosette;

public partial class Shell {
    static readonly Version CurrentVersion=typeof(Shell).Assembly.GetName().Version;
    static string VersionText=>CurrentVersion.ToString(3);
    const string Repo="https://github.com/R0SEele/Rosette";
    const string Latest="https://api.github.com/repos/R0SEele/Rosette/releases/latest";
    static readonly HttpClient client=new(){Timeout=Timeout.InfiniteTimeSpan};
    static readonly UpdateTransfer transfer=new(client,new GitHubSource(),TimeSpan.FromSeconds(45),TimeSpan.FromSeconds(1));
    internal enum PackageKind {Setup,Portable,Delta}
    internal record ReleaseInfo(Version Version,string Url,string Sha,long Size,PackageKind Kind=PackageKind.Setup);
    internal record UpdatePlan(ReleaseInfo Primary,ReleaseInfo Full,string Notes);
    readonly DispatcherTimer updateTimer=new(){Interval=TimeSpan.FromHours(12)};
    Version offered;
    string updateStatus="可在启动时及每 12 小时自动检查。";
    TextBlock updateInfo,updateBadge,transferText;
    ProgressBar updateBar;
    int downloaded;
    StackPanel livePanel;
    UpdatePlan plan;
    ReleaseInfo ready;
    string readyPath;
    bool checking,paused,applyOnExit;
    CancellationTokenSource download;
    Task transferTask=Task.CompletedTask;
    string BackgroundMarker=>Path.Combine(DataFolder,"update.background");
    bool CanApply=>File.Exists(Path.Combine(root,"Rosette.files.json"))&&!Directory.Exists(Path.Combine(root,".git"));
    string UpdateCache=>test!=null?Path.Combine(test,"updates"):
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Rosette","updates",
            Convert.ToHexString(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(root.ToUpperInvariant())))[..20]);
    string PauseMarker=>Path.Combine(UpdateCache,"paused");
    void EnableChecks(bool enabled,bool background=false){
        if(enabled)File.WriteAllText(AutoMarker,"1");
        else File.Delete(AutoMarker);
        if(enabled&&background&&CanApply)File.WriteAllText(BackgroundMarker,"1");
        else if(File.Exists(BackgroundMarker)){
            File.Delete(BackgroundMarker);
            if(download!=null)PauseUpdate();
            applyOnExit=false;
        }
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
        SetUpdate(DateTime.Now.ToString("MM/dd HH:mm")+(version==null?" 已是最新正式版。":" 发现新版本 "+version.ToString(3)));
        if(!changed)return;
        Sidebar();
        if(version!=null&&!Modal)Notice("发现 Rosette "+version.ToString(3)+"，可从左下角查看。");
    }
    string Badge()=>download!=null?"正在更新":ready!=null?(applyOnExit?"退出后更新":"更新已就绪"):
        paused?"继续更新":"新版 "+offered?.ToString(3);
    void SetUpdate(string status,string badge=null){
        updateStatus=status;
        if(updateInfo!=null)updateInfo.Text=status;
        if(transferText!=null)transferText.Text=status;
        if(updateBar!=null)updateBar.Value=downloaded;
        if(updateBadge!=null)updateBadge.Text=badge??Badge();
    }
    Button UpdateLink(){
        updateBadge=Txt(Badge(),13,Wine,true);
        return Tap(H(Icon("download",16,Wine).Gap(0,0,7),updateBadge),OpenUpdate,Pale,null,10);
    }
    internal static Version NewVersion(JsonNode data){
        var tag=data.S("tag_name");
        if(data.B("prerelease")||data.B("draft")||!tag.StartsWith('v')||!Version.TryParse(tag[1..],out var version))
            throw new InvalidDataException("没有可用的正式版本。");
        // A cache may still serve releases from the superseded numbering sequence.
        if(DateTimeOffset.TryParse(data.S("published_at"),out var published)&&
           published<=new DateTimeOffset(2026,12,22,8,35,38,TimeSpan.Zero))return null;
        version=new Version(version.Major,version.Minor,Math.Max(0,version.Build),Math.Max(0,version.Revision));
        return version>CurrentVersion?version:null;
    }
    internal static ReleaseInfo ParseRelease(JsonNode data)=>ParseAsset(data,PackageKind.Setup);
    internal static ReleaseInfo ParseAsset(JsonNode data,PackageKind kind){
        var version=NewVersion(data);
        if(version==null)return null;
        var tag=data.S("tag_name");
        var name=kind switch{
            PackageKind.Delta=>$"Rosette-from-v{VersionText}-Windows-x64.delta.zip",
            PackageKind.Portable=>$"Rosette-{tag}-Windows-x64.zip",
            _=>"Rosette-Setup.exe"
        };
        var url=Repo+"/releases/download/"+tag+"/"+name;
        var file=data.A("assets").FirstOrDefault(a=>a.S("browser_download_url")==url&&a.S("name")==name);
        var digest=file.S("digest");
        if(!digest.StartsWith("sha256:")||digest.Length!=71||!digest[7..].All(Uri.IsHexDigit)||
            !long.TryParse(file.S("size"),out var size)||size<=0||size>400_000_000){
            if(kind!=PackageKind.Setup)return null;
            throw new InvalidDataException("新版尚未提供可核对的安装包，请查看发布页。");
        }
        return new(version,url,digest[7..],size,kind);
    }
    internal static UpdatePlan SelectUpdate(JsonNode data,bool apply){
        var full=apply?ParseAsset(data,PackageKind.Portable):null;
        full??=ParseRelease(data);
        var delta=full.Kind==PackageKind.Portable?ParseAsset(data,PackageKind.Delta):null;
        return new(delta!=null&&delta.Size<full.Size?delta:full,full,ReleaseSummary(data));
    }
    internal static HttpRequestMessage Get(string url){
        var req=new HttpRequestMessage(HttpMethod.Get,url);
        req.Headers.UserAgent.ParseAdd("Rosette-Desktop/"+VersionText);
        return req;
    }
    static string ReleaseSummary(JsonNode data){
        var summary=data.S("body").Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries)
            .FirstOrDefault(s=>!s.StartsWith('#'));
        return summary==null?"可在版本历史中查看本次更新。":Brief(summary.TrimStart('-',' '),180);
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
}
