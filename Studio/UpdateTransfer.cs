using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;

namespace Rosette;

// Alternative sources can change the transport, never the trusted release metadata.
internal interface IUpdateSource {
    HttpRequestMessage Request(Shell.ReleaseInfo asset,long offset);
}
internal sealed class GitHubSource:IUpdateSource {
    public HttpRequestMessage Request(Shell.ReleaseInfo asset,long offset){
        var request=Shell.Get(asset.Url);
        if(offset>0)request.Headers.Range=new RangeHeaderValue(offset,null);
        return request;
    }
}

internal record TransferProgress(long Bytes,long Total,double Rate,string Status){
    public int Percent=>(int)(100*Bytes/Total);
    public static string Size(double n)=>n>=1048576?$"{n/1048576:0.##} MB":$"{n/1024:0.#} KB";
    public string Summary(){
        var line=$"{Status}  {Percent}%   ·   {Size(Bytes)} / {Size(Total)}";
        if(Rate<=0)return line;
        var left=TimeSpan.FromSeconds(Math.Min(86400,(Total-Bytes)/Rate));
        var eta=left.TotalMinutes>=1?$"{(int)left.TotalMinutes} 分 {left.Seconds} 秒":$"{Math.Ceiling(left.TotalSeconds)} 秒";
        return $"{line}\n{Size(Rate)}/s   ·   预计剩余 {eta}";
    }
}

internal sealed class UpdateTransfer(HttpClient client,IUpdateSource source,TimeSpan idle,TimeSpan retryDelay){
    const int Retries=4;
    static async Task<bool> Matches(string path,Shell.ReleaseInfo asset,CancellationToken cancel){
        if(!File.Exists(path)||new FileInfo(path).Length!=asset.Size)return false;
        await using var file=File.OpenRead(path);
        var sha=Convert.ToHexString(await SHA256.HashDataAsync(file,cancel));
        return sha.Equals(asset.Sha,StringComparison.OrdinalIgnoreCase);
    }
    public async Task<string> Fetch(Shell.ReleaseInfo asset,string cache,IProgress<TransferProgress> progress,CancellationToken cancel){
        Directory.CreateDirectory(cache);
        var target=Path.Combine(cache,asset.Sha.ToLowerInvariant()+(asset.Kind==Shell.PackageKind.Setup?".exe":".zip"));
        var part=target+".part";
        if(await Matches(target,asset,cancel))return target;
        File.Delete(target);
        long Length()=>File.Exists(part)?new FileInfo(part).Length:0;
        for(int attempt=0;;attempt++){
            cancel.ThrowIfCancellationRequested();
            try{
                if(Length()>asset.Size)File.Delete(part);
                if(Length()<asset.Size)await Receive(asset,part,Length(),progress,cancel);
                progress.Report(new(asset.Size,asset.Size,0,"正在校验"));
                if(!await Matches(part,asset,cancel)){
                    File.Delete(part);
                    throw new InvalidDataException("校验失败，已丢弃损坏的文件。");
                }
                File.Move(part,target);
                return target;
            }catch(Exception ex) when(ex is HttpRequestException or IOException or OperationCanceledException or InvalidDataException){
                cancel.ThrowIfCancellationRequested();
                if(attempt>=Retries)throw new IOException("多次下载未成功，稍后可继续。"+ex.Message,ex);
                progress.Report(new(Length(),asset.Size,0,$"正在重试 {attempt+1}/{Retries}"));
                await Task.Delay(retryDelay*(1<<attempt),cancel);
            }
        }
    }

    async Task Receive(Shell.ReleaseInfo asset,string path,long offset,IProgress<TransferProgress> progress,CancellationToken cancel){
        progress.Report(new(offset,asset.Size,0,offset==0?"正在连接":"正在续传"));
        using var request=source.Request(asset,offset);
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(cancel);
        timeout.CancelAfter(idle);
        using var response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,timeout.Token);
        if(response.StatusCode==HttpStatusCode.PartialContent){
            var range=response.Content.Headers.ContentRange;
            if(range==null||range.Unit!="bytes"||range.From!=offset||range.To!=asset.Size-1||range.Length!=asset.Size){
                File.Delete(path);
                throw new InvalidDataException("服务器返回的续传范围不符。");
            }
        }else if(response.StatusCode==HttpStatusCode.OK){
            offset=0; // A server ignoring Range returned the entire file.
        }else{
            if(response.StatusCode==HttpStatusCode.RequestedRangeNotSatisfiable)File.Delete(path);
            throw new HttpRequestException("下载服务返回 "+(int)response.StatusCode);
        }
        if(response.Content.Headers.ContentLength is long length&&length!=asset.Size-offset)
            throw new InvalidDataException("服务器返回的文件长度不符。");
        await using var input=await response.Content.ReadAsStreamAsync(timeout.Token);
        await using var file=new FileStream(path,offset==0?FileMode.Create:FileMode.Append,FileAccess.Write,FileShare.None,131072,true);
        var clock=Stopwatch.StartNew();
        var buffer=new byte[131072];
        long received=offset;
        double rate=0;
        while(file.Length<asset.Size){
            timeout.CancelAfter(idle);
            int count=await input.ReadAsync(buffer,timeout.Token);
            if(count==0)throw new EndOfStreamException("传输中断。");
            if(file.Length+count>asset.Size)throw new InvalidDataException("下载超出预期大小。");
            await file.WriteAsync(buffer.AsMemory(0,count),cancel);
            if(clock.ElapsedMilliseconds<450&&file.Length!=asset.Size)continue;
            double current=(file.Length-received)/Math.Max(.001,clock.Elapsed.TotalSeconds);
            rate=rate==0?current:rate*.65+current*.35;
            progress.Report(new(file.Length,asset.Size,rate,"正在下载"));
            received=file.Length;
            clock.Restart();
        }
    }
}
