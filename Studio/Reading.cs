using Markdig;
using Markdig.Syntax;
using Markdig.Syntax.Inlines;
using Markdig.Extensions.TaskLists;
using Doc=System.Windows.Documents;
using Tables=Markdig.Extensions.Tables;
using System.Text.RegularExpressions;

namespace Rosette;
public partial class Shell {
    // Render syntax nodes directly. No browser, script handling, network or file resolution.
    static readonly MarkdownPipeline ReaderPipeline=new MarkdownPipelineBuilder()
        .DisableHtml().UsePipeTables().UseTaskLists().UseEmphasisExtras().Build();
    static readonly FontFamily CodeFace=new("Cascadia Mono, Consolas, Microsoft YaHei UI");
    static bool IsMarkdown(string name)=>Path.GetExtension(name).ToLowerInvariant() is ".md" or ".markdown";
    static string Brief(string s,int size=78){
        var summary=Regex.Replace(s.Replace("\u0060","").Replace("**",""),@"\s+"," ").Trim();
        if(summary.Length<=size)return summary;
        var stop=summary.IndexOf('。');
        return stop>=10&&stop<size?summary[..(stop+1)]:summary[..(char.IsHighSurrogate(summary[size-1])?size-1:size)]+"…";
    }
    static void InlinesOf(ContainerInline source,Doc.InlineCollection dest){
        if(source==null)return;
        foreach(var item in source){
            switch(item){
                case LiteralInline t:dest.Add(new Doc.Run(t.Content.ToString()));break;
                case CodeInline c:dest.Add(new Doc.Run(c.Content){FontFamily=CodeFace,Foreground=C(Wine),Background=C(Pale)});break;
                case LineBreakInline:dest.Add(new Doc.LineBreak());break;
                case HtmlEntityInline e:dest.Add(new Doc.Run(e.Transcoded.ToString()));break;
                case TaskList task:dest.Add(new Doc.Run(task.Checked?"☑ ":"☐ "){Foreground=C(Wine)});break;
                case AutolinkInline a:dest.Add(new Doc.Run(a.Url){Foreground=C(Wine)});break;
                case ContainerInline inner:
                    var span=new Doc.Span();
                    if(item is EmphasisInline style){
                        if(style.DelimiterChar=='~')span.TextDecorations=TextDecorations.Strikethrough;
                        else{
                            if(style.DelimiterCount>=2)span.FontWeight=FontWeights.Bold;
                            if(style.DelimiterCount%2==1)span.FontStyle=FontStyles.Italic;
                        }
                    }
                    if(item is LinkInline link){
                        span.Foreground=C(Wine);span.ToolTip=link.Url;
                        if(link.IsImage)span.Inlines.Add(new Doc.Run("〔图片〕"));
                        else span.TextDecorations=TextDecorations.Underline;
                    }
                    InlinesOf(inner,span.Inlines);
                    dest.Add(span);break;
                default:dest.Add(new Doc.Run(item.ToString()));break;
            }
        }
    }
    static void DrawBlocks(ContainerBlock source,Doc.BlockCollection dest){
        foreach(var block in source){
            switch(block){
                case Tables.Table grid:
                    var table=new Doc.Table{CellSpacing=0,Margin=new Thickness(0,7,0,14)};
                    var rows=new Doc.TableRowGroup();table.RowGroups.Add(rows);
                    foreach(var r in grid.OfType<Tables.TableRow>()){
                        var row=new Doc.TableRow();
                        if(r.IsHeader){row.Background=C(Paper);row.FontWeight=FontWeights.Bold;}
                        foreach(var cell in r.OfType<Tables.TableCell>()){
                            var td=new Doc.TableCell{Padding=new Thickness(7,6,7,2),BorderBrush=C(Line),BorderThickness=new Thickness(.5)};
                            DrawBlocks(cell,td.Blocks);row.Cells.Add(td);
                        }
                        rows.Rows.Add(row);
                    }
                    dest.Add(table);break;
                case ListBlock list:
                    var items=new Doc.List{MarkerStyle=list.IsOrdered?TextMarkerStyle.Decimal:TextMarkerStyle.Disc,
                        Margin=new Thickness(0,3,0,8),Padding=new Thickness(26,0,0,0),MarkerOffset=6};
                    if(int.TryParse(list.OrderedStart,out var start)&&start>0)items.StartIndex=start;
                    foreach(var child in list.OfType<ListItemBlock>()){
                        var li=new Doc.ListItem();DrawBlocks(child,li.Blocks);items.ListItems.Add(li);
                    }
                    dest.Add(items);break;
                case QuoteBlock quote:
                    var callout=new Doc.Section{Background=C(Pale),BorderBrush=C(Wine),BorderThickness=new Thickness(3,0,0,0),
                        Padding=new Thickness(12,9,10,3),Margin=new Thickness(0,4,0,12)};
                    DrawBlocks(quote,callout.Blocks);dest.Add(callout);break;
                case ThematicBreakBlock:
                    dest.Add(new Doc.Paragraph{FontSize=1,BorderBrush=C(Line),BorderThickness=new Thickness(0,1,0,0),Margin=new Thickness(0,6,0,10)});break;
                case CodeBlock code:
                    dest.Add(new Doc.Paragraph(new Doc.Run(code.Lines.ToString())){FontFamily=CodeFace,FontSize=13,
                        Background=C(Paper),Padding=new Thickness(12),Margin=new Thickness(0,4,0,12)});break;
                case LeafBlock leaf:
                    var p=new Doc.Paragraph{Margin=new Thickness(0,1,0,8)};
                    if(leaf is HeadingBlock heading){
                        p.FontWeight=FontWeights.SemiBold;p.FontSize=heading.Level switch{1=>23,2=>18,_=>15.5};
                        p.Margin=new Thickness(0,heading.Level==1?6:13,0,7);
                        p.LineHeight=p.FontSize*1.5;
                    }
                    InlinesOf(leaf.Inline,p.Inlines);dest.Add(p);break;
                case ContainerBlock group:DrawBlocks(group,dest);break;
            }
        }
    }
    FrameworkElement Reading(string text,double height=450){
        try{
            var document=new Doc.FlowDocument{FontFamily=FontFamily,FontSize=14.5,LineHeight=24,Foreground=C(Ink),
                Background=C(Card),PagePadding=new Thickness(10,5,12,9),TextAlignment=TextAlignment.Left};
            DrawBlocks(Markdown.Parse(text,ReaderPipeline),document.Blocks);
            return new RichTextBox(document){IsReadOnly=true,IsDocumentEnabled=false,IsUndoEnabled=false,
                VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
                MaxHeight=height,Background=C(Card),Foreground=C(Ink),SelectionBrush=C("Selection"),
                BorderThickness=new Thickness(0),Padding=new Thickness(0)};
        }catch(Exception ex) when(ex is ArgumentException or InvalidOperationException or FormatException){
            return V(Desc("此文档的排版不兼容，已切换为原文。"),Input(text,10,int.MaxValue,true));
        }
    }
    FrameworkElement Fold(string text,int limit=100){
        if(text.Length<=limit&&text.Count(c=>c=='\n')<3)return Reading(text,180);
        var body=V();var summary=Txt(Brief(text,limit),13,Muted,false,true);
        var more=new Expander{Header=Txt("展开全文",12.5,Wine,true),Content=body};
        more.Expanded+=(_,_)=>{
            if(body.Children.Count==0)body.Put(Reading(text,340));
            summary.Visibility=Visibility.Collapsed;more.Header=Txt("收起全文",12.5,Wine,true);
        };
        more.Collapsed+=(_,_)=>{summary.Visibility=Visibility.Visible;more.Header=Txt("展开全文",12.5,Wine,true);};
        return V(summary,more.Gap(0,3)).Gap(0,3,0,5);
    }
    void PreviewText(string title,string name,string text,Action back=null,Action ask=null){
        var viewer=V();var controls=H();
        bool markdown=IsMarkdown(name);
        var pages=new List<string>();
        for(int start=0;start<text.Length;){
            int end=Math.Min(start+40000,text.Length);
            if(end<text.Length){
                var nl=text.LastIndexOf('\n',end-1,end-start);
                if(nl>start+20000)end=nl+1;
                if(char.IsHighSurrogate(text[end-1]))end--;
            }
            pages.Add(text[start..end]);start=end;
        }
        if(pages.Count==0)pages.Add("");
        int index=0;
        void Show(bool source){
            controls.Children.Clear();viewer.Children.Clear();
            if(back!=null)controls.Put(Btn("返回",back,"undo-2","bare"));
            if(ask!=null)controls.Put(Btn("问工程师",ask,"send","bare"));
            if(markdown)controls.Put(Btn("阅读",()=>Show(false),"book-open",source?"bare":"rose"),Btn("源码",()=>Show(true),"file-code-2",source?"rose":"bare"));
            if(pages.Count>1){
                var choice=Select(pages.Select((p,i)=>(i.ToString(),$"第 {i+1} / {pages.Count} 段")),index.ToString());
                choice.SelectionChanged+=(_,_)=>{index=choice.SelectedIndex;Show(source);};
                controls.Put(choice.Gap(8));
            }
            if(source){
                var raw=Input(pages[index],16,int.MaxValue,true);raw.FontFamily=CodeFace;viewer.Put(raw);
            }else{
                var view=Reading(pages[index],Math.Clamp(Sheet.MaxHeight-225,220,540));
                viewer.Put(view);
                if(view is RichTextBox reader){
                    var sections=reader.Document.Blocks.OfType<Doc.Paragraph>().Where(p=>p.FontSize>=15.5).ToList();
                    if(sections.Count>=2){
                        var jump=Select(new[]{("-1","跳转章节")}.Concat(sections.Select((p,i)=>
                            (i.ToString(),Brief(new Doc.TextRange(p.ContentStart,p.ContentEnd).Text,26))))).Wide(147);
                        jump.Tag="outline";
                        jump.SelectionChanged+=(_,_)=>{
                            var i=jump.SelectedIndex-1;
                            if(i>=0){
                                var top=sections[i].ContentStart.GetCharacterRect(Doc.LogicalDirection.Forward).Top;
                                reader.ScrollToVerticalOffset(Math.Max(0,reader.VerticalOffset+top-12));
                                jump.SelectedIndex=0;
                            }
                        };
                        controls.Put(jump.Gap(9));
                    }
                }
            }
        }
        Show(!markdown);
        Dialog(title,V(Row(null,Mono(name).Mid(),controls).Gap(0,0,0,10),Rule(),viewer.Gap(0,8)),
            "复制原文",()=>{Clipboard.SetText(text);Notice("已复制完整原文。");},820,"copy");
    }
}
