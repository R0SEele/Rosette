"""Build an allow-listed release. Requires a published Rosette.exe and NSIS 3."""
from pathlib import Path
import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
import zipfile

root=Path(__file__).resolve().parents[1]
version=(root/"Engine/VERSION").read_text(encoding="ascii").strip()
if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}",version) or max(map(int,version.split(".")))>65534:
    raise SystemExit("Expected a Windows-compatible major.minor.patch version")
parser=argparse.ArgumentParser()
parser.add_argument("--nsis",default="makensis")
parser.add_argument("--out",type=Path,default=root/"dist")
parser.add_argument("--tag",help="Require the matching release tag and release notes")
args=parser.parse_args()
if args.tag is not None:
    if args.tag!="v"+version:
        raise SystemExit(f"Tag {args.tag} does not match Engine/VERSION ({version})")
    if not (root/"docs"/f"{args.tag}.md").read_text(encoding="utf-8").strip():
        raise SystemExit("Missing release notes")

out=args.out.resolve()
out.mkdir(exist_ok=True,parents=True)
setup=out/"Rosette-Setup.exe"
portable=out/f"Rosette-v{version}-Windows-x64.zip"
files=["Rosette.exe","README.md","Engine/SolidPlate.exe","Engine/VERSION"]
files += ["Engine/"+name+".py" for name in
          "batches desktop design devices domains eda_pro engine fixture integrations quality repair runner skillhub storage team verification".split()]
for directory in ["Engine/runtime","Engine/library","Licenses"]:
    files.extend(sorted(f.relative_to(root).as_posix() for f in (root/directory).rglob("*")
                 if f.is_file() and f.suffix.lower() in {".exe",".cat",".dll",".pyd",".zip","._pth",".txt",".md",".json"}))
tracked=set(subprocess.check_output(["git","ls-files"],cwd=root,encoding="utf-8").splitlines())
if any(f not in tracked and f!="Rosette.exe" for f in files):
    raise SystemExit("Only package tracked code and runtimes. Unexpected files: "+str(set(files)-tracked-{"Rosette.exe"}))
if not {"Engine/runtime/python.exe","Engine/runtime/python312._pth","Engine/library/registry.json"}.issubset(files):
    raise SystemExit("Incomplete distribution")
with tempfile.TemporaryDirectory(prefix="rosette-package-") as temp:
    base=Path(temp)
    with zipfile.ZipFile(portable,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for name in files:
            z.write(root/name,"Rosette/"+name)
            dest=base/"payload"/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(root/name,dest)
    with zipfile.ZipFile(portable) as z:assert z.testzip() is None
    (base/"payload/installed.flag").write_text("Rosette Windows desktop\n",encoding="ascii")
    names=[Path(f) for f in files+["installed.flag"]]
    dirs={q for f in names for q in f.parents if q!=Path(".")}
    commands=[f'Delete "$INSTDIR\\{f}"' for f in names]
    commands.extend(f'RMDir "$INSTDIR\\{q}"' for q in sorted(dirs,key=lambda x:-len(x.parts)))
    (base/"remove.nsh").write_text("\n".join(commands)+"\n",encoding="utf-8-sig")
    subprocess.run([args.nsis,"/V2","/INPUTCHARSET","UTF8",f"/DVERSION={version}",f"/DSTAGING={base}",f"/DOUTPUT={setup}",str(root/"Packaging/Setup.nsi")],check=True)
(out/"SHA256SUMS.txt").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in [setup,portable]),encoding="ascii")
print("Packaged",len(files),"files at",out)
