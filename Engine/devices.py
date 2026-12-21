"""Local Plug and Play inventory and explicitly registered Linux controllers."""
import os,re,time,subprocess,socket,threading,shutil,json,ipaddress
import winreg,ctypes
from team import require,text
from runner import HIDDEN

def inventory():
    objects=[]
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Enum\USB") as root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            model=winreg.EnumKey(root,i)
            if not re.match("VID_",model):continue
            try:
                with winreg.OpenKey(root,model) as group:
                    for j in range(winreg.QueryInfoKey(group)[0]):
                        uid=winreg.EnumKey(group,j)
                        with winreg.OpenKey(group,uid) as dev:
                            instance=ctypes.c_ulong()
                            key="USB\\"+model+"\\"+uid
                            if ctypes.windll.cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(instance),ctypes.c_wchar_p(key),0)!=0:continue
                            def val(k):
                                try:return str(winreg.QueryValueEx(dev,k)[0]).split(";")[-1]
                                except OSError:return ""
                            label=val("FriendlyName") or val("DeviceDesc")
                            port=""
                            try:
                                with winreg.OpenKey(dev,"Device Parameters") as params:port=winreg.QueryValueEx(params,"PortName")[0]
                            except OSError:pass
                            known=bool(port or re.search("ST.?LINK|J.?Link|DAPLink|CMSIS|Renesas|USB Serial|UART|CP210|CH34|CH91|FTDI|FT232|Debug Probe|Rockchip|Pico|STM32|E2 Lite|Arduino|USB Blaster|XDS|VID_0483|VID_1366|VID_2207|VID_045B",label+" "+model,re.I))
                            if label and port:label=label.replace(" ("+port+")","")
                            objects.append(dict(key=model+"/"+uid,label=label or model,port=port,model=model,known=known))
            except OSError:continue
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DEVICEMAP\SERIALCOMM") as ports:
            for i in range(winreg.QueryInfoKey(ports)[1]):
                _,port,_=winreg.EnumValue(ports,i)
                if not any(o["port"]==port for o in objects):objects.append(dict(key="port/"+port,label="串行接口",port=port,model=port,known=True))
    except OSError:pass
    return objects

def ssh_record(d):
    host=text(d["host"],245)
    require(re.fullmatch(r"[a-zA-Z0-9.:-]+",host),"请填写单个主机名或 IP，不要附带端口或参数")
    try:ipaddress.ip_address(host)
    except ValueError:
        require(all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?",p) for p in host.split(".")),"请输入单个主机名或 IP 地址")
    user=text(d["user"],50)
    require(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*",user),"用户名不正确")
    port=int(d["port"])
    require(1<=port<=65535,"端口须为 1 到 65535")
    return dict(kind="ssh",name=text(d["name"],60),host=host,user=user,port=port)

def probe(d):
    try:
        with socket.create_connection((d["host"],d["port"]),timeout=2) as con:
            con.settimeout(2)
            end=time.monotonic()+2
            reply=b""
            while len(reply)<1024 and time.monotonic()<end:
                part=con.recv(256)
                if not part:break
                reply+=part
                if re.search(rb"(?m)^SSH-(?:2\.0|1\.99)-[!-~]+[^\n]*\n",reply):return "reachable"
            return "unknown"
    except socket.timeout:return "offline"
    except OSError:return "offline"

HEALTH=("uname -smr; uptime; "
        "if test -r /proc/device-tree/model; then tr -d '\\000' < /proc/device-tree/model; echo; fi; "
        "grep -E '^(MemTotal|MemAvailable):' /proc/meminfo; df -h /")

def ssh(d,terminal=False,health=False):
    d=ssh_record(d)
    exe=shutil.which("ssh.exe",path=os.path.join(os.environ["SystemRoot"],"System32","OpenSSH")) or shutil.which("ssh.exe")
    require(exe,"未检测到 Windows OpenSSH 客户端")
    cmd=[exe,"-p",str(d["port"]),"-o","ConnectTimeout=6","-o","ForwardAgent=no","-o","ClearAllForwardings=yes","-l",d["user"]]
    if terminal:
        subprocess.Popen(cmd+[d["host"]],creationflags=subprocess.CREATE_NEW_CONSOLE)
        return "已请求打开系统 SSH 终端。首次连接请核对主机指纹。"
    try:
        result=subprocess.run(cmd+["-T","-o","StrictHostKeyChecking=yes","-o","BatchMode=yes","-o","UpdateHostKeys=no",d["host"],HEALTH if health else "uname -sm; uptime"],stdin=subprocess.DEVNULL,capture_output=True,timeout=12,creationflags=HIDDEN)
    except subprocess.TimeoutExpired:raise ValueError("登录超时，请确认 SSH 服务与网络") from None
    if result.returncode:
        raise ValueError("未验证登录。请在 SSH 终端核对主机指纹并确认本机密钥和账号。")
    info=result.stdout.decode("utf-8","replace")[:1800].strip()
    require(info,"主控未返回系统信息，请在终端核对")
    return info

class Monitor:
    def __init__(self):
        self.cache={}
        self.busy=set()
        self.lock=threading.RLock()
    def status(self,records,force=False):
        try: listing=inventory();err=""
        except OSError:listing=[];err="Windows 设备列表读取失败"
        data=[]
        for record in records:
            d=record.copy()
            if d["kind"]=="ssh":
                with self.lock:
                    token=d["id"]
                    t,state,verified,info=self.cache.get(token,(0,"checking",0,""))
                    if (force or time.time()-t>=16) and token not in self.busy:
                        self.busy.add(token)
                        threading.Thread(target=self.check,args=(d.copy(),),daemon=True).start()
                    d["state"]="checking" if time.time()-t>24 else "verified" if 0<=time.time()-verified<45 and state=="reachable" else state
                    d["checked"]=int(t*1000)
                    d["summary"]=info if d["state"]=="verified" else ""
            else:
                item=next((item for item in listing if item["key"]==d["key"]),None)
                d.update(state="unknown" if err else "present" if item else "missing",port=item["port"] if item else "")
            data.append(d)
        return dict(usb=listing,devices=data,error=err)
    def check(self,d):
        token=d["id"]
        try:
            s=probe(d)
            with self.lock:
                _,_,verified,info=self.cache.get(token,(0,None,0,""))
                self.cache[token]=(time.time(),s,verified if s=="reachable" else 0,info)
        finally:
            with self.lock:self.busy.discard(token)
    def verify(self,d,health=False):
        with self.lock:self.cache.pop(d["id"],None)
        info=ssh(d,health=health)
        with self.lock:self.cache[d["id"]]=(time.time(),"reachable",time.time(),"\n".join(info.splitlines()[:2])[:450])
        return info
