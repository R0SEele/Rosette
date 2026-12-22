using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;

namespace Rosette;

public partial class Shell {
    sealed class OfflineServer(Func<HttpRequestMessage,CancellationToken,Task<HttpResponseMessage>> send):HttpMessageHandler {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)=>send(req,token);
    }
    sealed class Observations:IProgress<TransferProgress>{
        public readonly List<TransferProgress> Values=[];
        public void Report(TransferProgress p)=>Values.Add(p);
    }
    async Task CheckTransfer(JsonNode sample,string tag){
        var release=sample.DeepClone();
        Expect(NewVersion(new JsonObject{["tag_name"]="v1.4.2",["published_at"]="2026-12-22T08:35:38Z"})==null,"stale pre-launch release");
        void Add(string name,int size)=>release.A("assets").Add(new JsonObject{
            ["browser_download_url"]=Repo+"/releases/download/"+tag+"/"+name,["name"]=name,
            ["size"]=size,["digest"]="sha256:"+new string('b',64)});
        Add($"Rosette-{tag}-Windows-x64.zip",71000000);
        Add("Rosette-from-v0.0.1-Windows-x64.delta.zip",250000);
        Expect(SelectUpdate(release,true).Primary.Kind==PackageKind.Portable,"wrong base delta offered");
        Add($"Rosette-from-v{VersionText}-Windows-x64.delta.zip",512000);
        plan=SelectUpdate(release,true);
        Expect(plan.Primary.Kind==PackageKind.Delta&&SelectUpdate(release,false).Primary.Kind==PackageKind.Setup,"package choice");
        var data=new byte[300000];new Random(123).NextBytes(data);
        var asset=plan.Primary with{Sha=Convert.ToHexString(SHA256.HashData(data)),Size=data.Length};
        var progress=new Observations();
        HttpResponseMessage Reply(int offset,bool full=false){
            var response=new HttpResponseMessage(full?HttpStatusCode.OK:HttpStatusCode.PartialContent){
                Content=new ByteArrayContent(data[offset..])
            };
            if(!full)response.Content.Headers.ContentRange=new ContentRangeHeaderValue(offset,data.Length-1,data.Length);
            return response;
        }
        foreach(string mode in new[]{"resume","range ignored","bad offset","idle","bad hash","cancel","truncated"}){
            var dir=Path.Combine(UpdateCache,mode);
            Directory.CreateDirectory(dir);
            var part=Path.Combine(dir,asset.Sha.ToLowerInvariant()+".zip.part");
            const int start=54231;
            File.WriteAllBytes(part,data[..start]);
            using var cancel=new CancellationTokenSource();
            int calls=0;
            using var http=new HttpClient(new OfflineServer(async(req,token)=>{
                calls++;
                var from=req.Headers.Range?.Ranges.Single().From??0;
                if(calls==1){
                    Expect(from==start,"missing resume range");
                    switch(mode){
                        case "range ignored":return Reply(0,true);
                        case "bad offset":return Reply(100);
                        case "idle":await Task.Delay(Timeout.Infinite,token);break;
                        case "cancel":cancel.Cancel();token.ThrowIfCancellationRequested();break;
                        case "bad hash":
                            var corrupt=Reply(start);
                            corrupt.Content=new ByteArrayContent(new byte[data.Length-start]);
                            corrupt.Content.Headers.ContentRange=new ContentRangeHeaderValue(start,data.Length-1,data.Length);
                            return corrupt;
                        case "truncated":
                            var shortFile=Reply(start);
                            shortFile.Content=new ByteArrayContent(data[start..(start+12)]);
                            shortFile.Content.Headers.ContentLength=data.Length-start;
                            shortFile.Content.Headers.ContentRange=new ContentRangeHeaderValue(start,data.Length-1,data.Length);
                            return shortFile;
                    }
                }
                Expect(from==(mode is "bad offset" or "bad hash"?0:mode=="truncated"?start+12:start),"incorrect retry offset");
                return Reply((int)from,from==0);
            }));
            var fetcher=new UpdateTransfer(http,new GitHubSource(),TimeSpan.FromMilliseconds(250),TimeSpan.Zero);
            if(mode=="cancel"){
                try{await fetcher.Fetch(asset,dir,progress,cancel.Token);throw new Exception("pause ignored");}
                catch(OperationCanceledException){}
                Expect(new FileInfo(part).Length==start,"pause discarded bytes");
            }
            var completed=await fetcher.Fetch(asset,dir,progress,CancellationToken.None);
            Expect(File.ReadAllBytes(completed).SequenceEqual(data)&&!File.Exists(part),"incomplete "+mode);
            await fetcher.Fetch(asset,dir,progress,CancellationToken.None);
            Expect(calls==(mode is "resume" or "range ignored"?1:2),"retry/cache failure "+mode);
        }
        Expect(progress.Values.Any(p=>p.Rate>0&&p.Summary().Contains("预计剩余")),"no transfer speed");
        var oldStatus=updateStatus;
        download=new CancellationTokenSource();
        downloaded=56;
        SetUpdate(new TransferProgress(286720,512000,89000,"正在下载").Summary());
        UpdateDialog();await Snap("background-update");
        await ClickTest("在后台继续");
        Expect(!Modal&&!busy&&download!=null,"background transfer blocked the UI");
        download.Dispose();download=null;downloaded=0;plan=null;
        SetUpdate(oldStatus);
    }
}
