"""Transactional SQLite storage for Rosette. No model-generated SQL or file names."""
import json, sqlite3, re
from pathlib import Path
from team import require

def encode(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"))

class Store:
    def __init__(self,folder):
        root=Path(folder)
        root.mkdir(exist_ok=True,parents=True)
        self.path=root/"Rosette.sqlite3"
        require(not root.is_symlink() and not root.is_junction() and not self.path.is_symlink(),"数据目录或文件不能重定向")
        self.db=sqlite3.connect(self.path,timeout=10,check_same_thread=False)
        self.db.executescript("""
        PRAGMA foreign_keys=ON;
        PRAGMA secure_delete=ON;
        PRAGMA journal_mode=DELETE;
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS snapshots(project TEXT REFERENCES projects(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,PRIMARY KEY(project,kind,revision));
        CREATE TABLE IF NOT EXISTS question_images(project TEXT REFERENCES projects(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL, body BLOB NOT NULL, PRIMARY KEY(project,seq));
        CREATE TABLE IF NOT EXISTS conversations(project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY);
        PRAGMA user_version=1;
        """)
        # Import an older data directory just once. A purged project cannot reappear.
        with self.db:
            for source in root.glob("*/project.json"):
                key=source.parent.name
                if not re.fullmatch("[0-9a-f]{16}",key):continue
                if self.db.execute("SELECT 1 FROM imports WHERE id=?",(key,)).fetchone():continue
                p=json.loads(source.read_text("utf8"))
                require(p["id"]==key,"项目目录与编号不符")
                self.db.execute("INSERT INTO projects VALUES(?,?,?)",(key,p["rev"],encode(p)))
                for f in source.parent.glob("*.json"):
                    match=re.fullmatch(r"(revision|before-delete)-(\d+)\.json",f.name)
                    if not match:continue
                    old=json.loads(f.read_text("utf8"))
                    require(old["id"]==key and old["rev"]==int(match[2]),"历史版本校验失败")
                    self._snapshot(old,"remove" if match[1]=="before-delete" else "revise")
                self.db.execute("INSERT INTO imports VALUES(?)",(key,))
    def projects(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM projects ORDER BY rowid")]
    def save(self,p,images=None):
        with self.db:
            self.db.execute("""INSERT INTO projects VALUES(?,?,?) ON CONFLICT(id) DO UPDATE
                SET revision=excluded.revision,payload=excluded.payload""",(p["id"],p["rev"],encode(p)))
            if images:
                self.db.executemany("INSERT INTO question_images VALUES(?,?,?)",
                                    [(p["id"],seq,body) for seq,body in images.items()])
    def picture(self,pid,seq):
        row=self.db.execute("SELECT body FROM question_images WHERE project=? AND seq=?",(pid,seq)).fetchone()
        require(row,"答复图片缺失，请检查项目数据")
        return row[0]
    def _snapshot(self,p,kind):
        self.db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?)",(p["id"],kind,p["rev"],encode(p)))
    def snapshot(self,p,kind):
        with self.db:self._snapshot(p,kind)
    def read_snapshot(self,pid,kind,rev):
        rec=self.db.execute("SELECT payload FROM snapshots WHERE project=? AND kind=? AND revision=?",(pid,kind,rev)).fetchone()
        require(rec,"找不到对应历史版本")
        return json.loads(rec[0])
    def purge(self,records):
        with self.db:
            for key,p in records.items():
                require(p.get("trashed") and self.db.execute("DELETE FROM projects WHERE id=? AND revision=? AND payload=?",
                        (key,p["rev"],encode(p))).rowcount==1,"项目有变化，已取消删除")
    def conversation(self,pid):
        row=self.db.execute("SELECT payload FROM conversations WHERE project=?",(pid,)).fetchone()
        return json.loads(row[0]) if row else []
    def save_conversation(self,pid,entries):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO conversations VALUES(?,?)",(pid,encode(entries[-50:])))
    def close(self):self.db.close()
