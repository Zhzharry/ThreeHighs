"""Render the full design and a traceable first/last source extract. Windows fonts."""
from pathlib import Path
from hashlib import sha256
import json
import os
from functools import lru_cache
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import fitz

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
OUT = Path("output/pdf/V1.2")
OUT.mkdir(exist_ok=True, parents=True)
DOCS = Path("docs/软著")
SW = "三高健康管理微信小程序 V1.2"
W, H = A4
M = 46
WIDTH = W-2*M
NAVY = "#152D40"
TEAL = "#076C65"
GREY = "#476175"
fonts = Path(os.environ.get("WINDIR","C:/Windows")) / "Fonts"
for face, file in (("body","simsun.ttc"),("heading","simhei.ttf"),("mono","consola.ttf")):
    pdfmetrics.registerFont(TTFont(face, str(fonts/file)))
outputs = []


def make(title):
    path = OUT / (title + ".pdf")
    outputs.append(path)
    canvas = Canvas(str(path), pagesize=A4, invariant=1, pageCompression=1)
    canvas.setTitle(SW+" "+title)
    canvas.setAuthor("")
    return canvas


def label(c, x, y, text, face="body", size=11, color=NAVY, right=False):
    c.setFont(face, size)
    c.setFillColor(HexColor(color))
    (c.drawRightString if right else c.drawString)(x, y, text)


def frame(c, title, number, count, left, right):
    label(c,M,H-37,SW,"heading",11,TEAL)
    label(c,W-M,H-37,f"{title}     {number:02d} / {count:02d}","heading",10,NAVY,True)
    c.setStrokeColor(HexColor(TEAL))
    c.setLineWidth(1)
    c.line(M,H-48,W-M,H-48)
    c.setStrokeColor(HexColor("#BFCECE"))
    c.setLineWidth(.6)
    c.line(M,45,W-M,45)
    label(c,M,29,left,"body",9,GREY)
    label(c,W-M,29,right,"body",9,GREY,True)


@lru_cache(None)
def width(ch,face):
    return pdfmetrics.stringWidth(ch,face,1)


def wrap(text, size, code=False):
    line, n = "", 0
    for ch in text:
        face = "mono" if code and ch.isascii() else "body"
        w = width(ch,face)*size
        if n+w > WIDTH-(0 if code else size) and line:
            if not code and ch in "，。；、）】”！？" and n+w<=WIDTH:
                line += ch
                n+=w
                continue
            yield line
            line,n = "",0
        line += ch
        n += w
    if line:
        yield line


def design():
    title = "软件设计说明书"
    c = make(title)
    blocks = (DOCS/(title+"V1.2.md")).read_text("utf8").split("\n## ")[1:]
    for page, block in enumerate(blocks,1):
        section, body = block.split("\n",1)
        frame(c,title,page,len(blocks),"系统设计与实现",section)
        label(c,M,H-83,section,"heading",18)
        for size in (11.6,11.3,11,10.7,10.4,10.1,9.8):
            rows = []
            for p in body.splitlines():
                if not p.strip():
                    continue
                if p.startswith("### "):
                    rows.append((True,p[4:]))
                else:
                    rows.extend((False,t) for t in wrap("　　"+p.strip(),size))
            leading = (H-166-8*sum(h for h,_ in rows))/len(rows)
            if leading >= size*1.31:
                break
        assert len(rows)>=30 and leading >= size*1.20, (section,size,leading)
        y = H-105
        for header,row in rows:
            if header:
                y-=6
                label(c,M,y,row,"heading",size+1.1,TEAL)
                y-=2
            else:
                label(c,M,y,row,"body",size)
            y-=leading
        print(section,len(rows),"rows",size,"pt")
        c.showPage()
    c.save()


def files():
    yield Path("backend/run.py")
    yield from sorted(Path("backend/app").rglob("*.py"))
    yield from sorted(Path("backend/migrations/versions").glob("*.py"))
    for name in ("server.mjs","common.js","index.html","styles.css","app.js","admin.html","admin.css","admin.js","exercises.js","fitness.js","fitness.css","monitoring.js","monitoring.css","nutrition.js","nutrition.css"):
        yield Path("frontend/preview")/name
    base = Path("frontend/miniprogram")
    for name in ("app.js","app.wxss","services/api.js","services/exercises.js","pages/daily/meal.js"):
        yield base/name
    for page in reversed(json.loads((base/"app.json").read_text("utf8"))["pages"]):
        for ext in (".wxss",".wxml",".js"):
            yield base/(page+ext)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def source():
    title = "源程序鉴别材料"
    c = make(title)
    rows, manifest = [],[]
    for file in files():
        lines = file.read_text("utf-8-sig").splitlines()
        start = len(rows)+1
        rows.extend((file.as_posix(), i, t.expandtabs(4).rstrip()) for i,t in enumerate(lines,1) if t.strip())
        if len(rows)>=start:
            manifest.append(f"|{file.as_posix()}|{len(lines)}|{start}–{len(rows)}|{digest(file)}|")
    n = len(rows)//52
    keep = [i for i in range(n) if i<30 or i>=n-30]
    print("source", len(rows), "nonempty lines", n, "full pages", len(keep), "selected")
    index = []
    sizes = []
    for page,i in enumerate(keep,1):
        lo, hi = i*len(rows)//n, (i+1)*len(rows)//n
        batch = rows[lo:hi]
        assert len(batch)>=50
        first, last = batch[0],batch[-1]
        index.append(f"|{page}|{i+1}|{lo+1}–{hi}|{first[0]} L{first[1]}|{last[0]} L{last[1]}|")
        frame(c,title,page,len(keep),first[0]+f"   L{first[1]}",f"原稿第 {i+1} 页   共 {n} 页")
        for size in [9.6,9.3,9,8.7,8.4,8.1,7.8,7.5,7.2,6.9,6.6]:
            wrapped = [(num if j==0 else "",part) for _,num,t in batch for j,part in enumerate(wrap(t,size,True))]
            leading = (H-119)/len(wrapped)
            if leading >= size*1.17:
                break
        assert leading>=size*1.04, (page,size,leading)
        sizes.append(size)
        y=H-68
        for num,t in wrapped:
            if num:
                label(c,M-7,y,str(num),"mono",7,GREY,True)
            x=M
            for ch in t:
                face = "mono" if ch.isascii() else "body"
                if ch!=" ":
                    label(c,x,y,ch,face,size,"#152A36")
                x+=width(ch,face)*size
            y-=leading
        c.showPage()
    c.save()
    print("font range", min(sizes),max(sizes))
    return "\n".join([f"# {SW} 取材核对表","",
        f"从下表顺序选取 {len(manifest)} 个文件，保留 {len(rows)} 行非空源代码。按等分规则排为 {n} 页，取前后连续各 30 页，共 {len(keep)} 页。页眉为提交序号，页脚为原稿起始文件、行号和页次。页边数字为文件内行号。空行省略，制表符扩为四格，折行不另计数。","",
        "本清单仅用于内部复核。没有收录第三方图表源文件、开发配置、密钥文件、历史未注册页面、用户上传文件、测试及依赖目录。仍需逐页核对授权与个人信息。文件散列基于本次工作区实际字节。","",
        "## 分页定位","","|提交页|原稿页|非空代码行区间|起始|末尾|","|---|---|---|---|---|",*index,"",
        "## 文件顺序","","|路径|物理行数|非空代码行区间|SHA-256|","|---|---|---|---|",*manifest,"","## 成品校验值",""])


if __name__ == "__main__":
    design()
    contents = source()
    for p in outputs:
        with fitz.open(p) as doc:
            for page in doc:
                text = page.get_text()
                assert "三高健康管理微信小程序" in text and "\ufffd" not in text
                assert len(text)>300
                assert all(x0>7 and x1<W-7 and y0>=5 and y1<H-6 for x0,y0,x1,y1,*_ in page.get_text("blocks"))
            contents+=f"\n- {p.name}　{len(doc)} 页　{digest(p)}\n"
    (DOCS/"取材核对表V1.2.md").write_text(contents,"utf8")
