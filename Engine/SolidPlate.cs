using System;
using System.IO;
using System.Globalization;
using System.Diagnostics;
using System.Text;
using SolidWorks.Interop.sldworks;
class SolidPlate {
    static void Need(bool ok,string msg){if(!ok)throw new Exception(msg);}
    static double Length(string s){
        double v=double.Parse(s,CultureInfo.InvariantCulture);
        Need(v>0 && v<5000,"尺寸必须为 0 至 5000 mm 之间的正数");
        return v/1000.0;
    }
    static void Validate(ModelDoc2 doc,double volume){
        object[] bodies=(object[])((PartDoc)doc).GetBodies2(0,false);
        Need(bodies!=null && bodies.Length==1,"零件必须有一个实体");
        Body2 body=(Body2)bodies[0];
        double[] props=(double[])body.GetMassProperties(1);
        Need(props!=null && props.Length>3 && Math.Abs(props[3]-volume)<volume*.0001,"回读体积与参数不一致");
        Need(body.GetFaceCount()==10,"未检测到预期的十个面");
    }
    [STAThread]static int Main(string[] args){
        Console.OutputEncoding=new UTF8Encoding(false);
        SldWorks sw=null;ModelDoc2 doc=null;
        bool isolated=false;
        try{
            string path=Path.GetFullPath(args[0]);
            Need(!File.Exists(path) && path.EndsWith(".sldprt",StringComparison.OrdinalIgnoreCase),"目标文件已存在或后缀错误");
            double w=Length(args[1]),h=Length(args[2]),d=Length(args[3]),s=Length(args[4]),z=Length(args[5]);
            Need(d/2<s && 2*s+d<Math.Min(w,h),"孔径和边距不匹配");
            string template=args[6];Need(File.Exists(template),"找不到零件模板");
            Need(Process.GetProcessesByName("SLDWORKS").Length==0,"已有 SOLIDWORKS 进程，请先自行保存并关闭，再启动独立建模。也可使用 DXF 导入。");
            sw=(SldWorks)Activator.CreateInstance(Type.GetTypeFromProgID("SldWorks.Application",true));
            isolated=sw.GetDocumentCount()==0;
            Need(isolated,"已有文档，取消操作");
            sw.Visible=false;
            doc=(ModelDoc2)sw.NewDocument(template,0,0,0);
            Need(doc!=null,"未能新建零件");
            Feature plane=(Feature)doc.FirstFeature();
            while(plane!=null && plane.GetTypeName2()!="RefPlane")plane=(Feature)plane.GetNextFeature();
            Need(plane!=null && plane.Select2(false,0),"找不到基准面");
            SketchManager sk=doc.SketchManager;
            sk.InsertSketch(true);
            Need(sk.ActiveSketch!=null,"草图未激活");
            sk.CreateCornerRectangle(0,0,0,w,h,0);
            foreach(double x in new[]{s,w-s})foreach(double y in new[]{s,h-s})
                Need(sk.CreateCircleByRadius(x,y,0,d/2)!=null,"绘制孔轮廓失败");
            sk.InsertSketch(true);
            Feature feature=doc.FeatureManager.FeatureExtrusion2(true,false,false,0,0,z,0,false,false,false,false,0,0,false,false,false,false,true,true,true,0,0,false);
            Need(feature!=null,"拉伸失败");
            doc.ForceRebuild3(false);
            double volume=(w*h-Math.PI*d*d)*z;
            Validate(doc,volume);
            int err=0,warn=0;
            Need(doc.Extension.SaveAs(path,0,1,null,ref err,ref warn)&&err==0&&File.Exists(path),"保存失败 "+err);
            sw.CloseDoc(doc.GetTitle());doc=null;
            doc=sw.OpenDoc6(path,1,1,"",ref err,ref warn);
            Need(doc!=null && err==0,"重开失败 "+err);
            Validate(doc,volume);
            Console.WriteLine("原生零件已保存并重新打开，回读确认单一实体、10 个面与体积 "+Math.Round(volume*1e9,3)+" mm³。\n"+path);return 0;
        }catch(Exception e){Console.WriteLine("未确认生成成功。"+e.Message);return 1;}
        finally{
            try{if(isolated && sw!=null){if(doc!=null)sw.CloseDoc(doc.GetTitle());if(sw.GetDocumentCount()==0)sw.ExitApp();}}catch{}
        }
    }
}
