"""
Base Agent — all specialist agents inherit from this
New in v5:
- Full document tools (DOCX, PDF, Excel, PPTX)
- Stricter code completeness enforcement in system prompt
- patch_file tool for targeted edits without full reruns
- database query tool (SQLite)
"""

import json, re, os, subprocess, tempfile, sys, sqlite3
import requests

ALL_TOOL_DOCS = {
    # ── Code & execution ──────────────────────────────────────────
    "run_code":       "run_code(language, code) — execute Python/bash/JS, returns stdout+stderr",
    "write_file":     "write_file(filename, content) — write complete file to workspace/",
    "patch_file":     "patch_file(filename, old_code, new_code) — replace a specific section in a file",
    "read_file":      "read_file(filename) — read file from workspace/",
    "list_files":     "list_files(path='.') — list workspace files",
    "shell":          "shell(command) — run terminal command in workspace/",
    # ── Web ───────────────────────────────────────────────────────
    "web_search":     "web_search(query) — search the web, returns top results",
    "scrape_url":     "scrape_url(url) — fetch and extract text from a webpage",
    # ── Project ───────────────────────────────────────────────────
    "create_project": "create_project(name, type) — scaffold project: fastapi/react/python/node/fullstack",
    "git_op":         "git_op(op, args) — git: init/add/commit/status/log/diff",
    # ── Documents ─────────────────────────────────────────────────
    "create_docx":    'create_docx(filename, title, sections) — create Word doc. sections=[{"heading":"...","content":"...","level":1}]',
    "create_pdf":     "create_pdf(filename, title, content) — create PDF. content supports # headings and - bullets",
    "create_excel":   'create_excel(filename, sheets) — create Excel. sheets=[{"name":"Sheet1","headers":["A","B"],"rows":[[1,2]]}]',
    "create_pptx":    'create_pptx(filename, title, slides) — create PowerPoint. slides=[{"title":"...","content":["bullet1"]}]',
    "read_pdf":       "read_pdf(filename) — extract text from PDF in workspace/",
    # ── Database ──────────────────────────────────────────────────
    "sqlite_query":   "sqlite_query(db_file, sql) — run SQL on a SQLite database in workspace/",
}

WORKSPACE = os.path.abspath("workspace")
os.makedirs(WORKSPACE, exist_ok=True)


class BaseAgent:
    role = "general"
    name = "Agent"
    icon = "⚡"
    allowed_tools: list = list(ALL_TOOL_DOCS.keys())
    system_prompt  = "You are a helpful AI assistant."

    def __init__(self, model_manager):
        self.mm = model_manager

    def _build_system(self):
        tools_section = "\n".join(
            f"  - {ALL_TOOL_DOCS[t]}"
            for t in self.allowed_tools if t in ALL_TOOL_DOCS
        )
        return f"""{self.system_prompt}

## TOOL USAGE — EXACT FORMAT REQUIRED
```tool
{{"tool": "TOOL_NAME", "params": {{"key": "value"}}}}
```

Available tools:
{tools_section}

## ABSOLUTE CODE RULES — NEVER BREAK THESE
1. ALWAYS write COMPLETE files. Never write "..." or "# rest of code here" or placeholders.
2. For React/web apps: include ALL components, ALL styles, ALL logic in the files.
3. If a file is long, write it all. There is no length limit.
4. After writing files, run them to verify they work. Fix errors immediately.
5. Never show raw ```tool blocks in your explanation text — describe what you are doing instead.
6. For React apps: write real, functional components with actual working code, not skeletons.

## WORKFLOW
- Think → Plan briefly in text → Execute with tools → Verify → Report
"""

    def run(self, task: str, context: str = "", model: str = None, feedback: str = ""):
        """Yields: type=text/tool_start/tool_result/error"""
        system  = self._build_system()
        content = task
        if feedback:
            content = f"Previous attempt feedback: {feedback}\n\nOriginal task: {task}"
        if context:
            content = f"## Context from previous work:\n{context}\n\n## Your task:\n{content}"

        messages = [
            {"role": "system",  "content": system},
            {"role": "user",    "content": content},
        ]
        actual_model = model or self.mm.best_model_for_role(self.role)

        full_response = ""
        for chunk in self.mm.generate(actual_model, messages, role=self.role):
            if chunk["type"] == "text":
                full_response += chunk["content"]
            elif chunk["type"] == "error":
                yield chunk; return

        display = self._strip_tool_blocks(full_response)
        if display.strip():
            yield {"type": "text", "content": display}

        tool_calls = [t for t in self._extract_tools(full_response) if t["tool"] in self.allowed_tools]
        if not tool_calls:
            return

        tool_results = []
        for call in tool_calls:
            yield {"type": "tool_start", "tool": call["tool"]}
            result = self._dispatch(call["tool"], call["params"])
            tool_results.append({"tool": call["tool"], "result": result})
            yield {"type": "tool_result", "tool": call["tool"], "result": result}

        results_text = "\n\n".join(f"[{r['tool']}]:\n{r['result']}" for r in tool_results)
        messages += [
            {"role": "assistant", "content": full_response},
            {"role": "user", "content": f"Tool results:\n{results_text}\n\nContinue — fix errors if any, otherwise confirm completion."}
        ]

        follow = ""
        for chunk in self.mm.generate(actual_model, messages, role=self.role):
            if chunk["type"] == "text":
                follow += chunk["content"]

        nested = [t for t in self._extract_tools(follow) if t["tool"] in self.allowed_tools]
        clean  = self._strip_tool_blocks(follow)

        if nested:
            if clean.strip(): yield {"type": "text", "content": "\n" + clean}
            for call in nested:
                yield {"type": "tool_start", "tool": call["tool"]}
                result = self._dispatch(call["tool"], call["params"])
                yield {"type": "tool_result", "tool": call["tool"], "result": result}
        elif clean.strip():
            yield {"type": "text", "content": "\n" + clean}

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _strip_tool_blocks(self, text):
        text = re.sub(r"```tool\s*\{.*?\}\s*```", "", text, flags=re.DOTALL)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    def _extract_tools(self, text):
        calls = []
        for m in re.finditer(r"```tool\s*(\{.*?\})\s*```", text, re.DOTALL):
            try:
                d = json.loads(m.group(1).strip())
                if d.get("tool"): calls.append({"tool": d["tool"], "params": d.get("params", {})})
            except: pass
        return calls

    def _safe(self, f):
        p = os.path.normpath(os.path.join(WORKSPACE, f))
        if not p.startswith(WORKSPACE): raise ValueError("Path traversal blocked")
        return p

    # ── Tool implementations ──────────────────────────────────────────────────
    def _dispatch(self, tool, params):
        try:
            match tool:
                case "run_code":       return self._run_code(params["language"], params["code"])
                case "write_file":     return self._write_file(params["filename"], params["content"])
                case "patch_file":     return self._patch_file(params["filename"], params["old_code"], params["new_code"])
                case "read_file":      return self._read_file(params["filename"])
                case "list_files":     return self._list_files(params.get("path", "."))
                case "shell":          return self._shell(params["command"])
                case "web_search":     return self._web_search(params["query"])
                case "scrape_url":     return self._scrape(params["url"])
                case "create_project": return self._create_project(params["name"], params.get("type","python"))
                case "git_op":         return self._git_op(params["op"], params.get("args",""))
                case "create_docx":    return self._create_docx(params)
                case "create_pdf":     return self._create_pdf(params)
                case "create_excel":   return self._create_excel(params)
                case "create_pptx":    return self._create_pptx(params)
                case "read_pdf":       return self._read_pdf(params["filename"])
                case "sqlite_query":   return self._sqlite(params["db_file"], params["sql"])
                case _:                return f"Unknown tool: {tool}"
        except KeyError as e: return f"Missing param: {e}"
        except Exception as e: return f"Tool error: {e}"

    def _run_code(self, lang, code):
        lang = lang.lower()
        if lang in ("python","py"):
            with tempfile.NamedTemporaryFile(mode="w",suffix=".py",delete=False,dir=WORKSPACE) as f:
                f.write(code); tmp=f.name
            try:
                r = subprocess.run([sys.executable,tmp],capture_output=True,text=True,timeout=60,cwd=WORKSPACE)
                out=(r.stdout or "")+(f"\nSTDERR:{r.stderr}" if r.stderr else "")
                return out.strip() or "Ran (no output)"
            except subprocess.TimeoutExpired: return "Timeout 60s"
            finally: os.unlink(tmp)
        elif lang in ("bash","sh","shell"):
            r = subprocess.run(code,shell=True,capture_output=True,text=True,timeout=60,cwd=WORKSPACE,executable="/bin/bash")
            return ((r.stdout or "")+(f"\nSTDERR:{r.stderr}" if r.stderr else "")).strip()
        return f"Unsupported language: {lang}"

    def _write_file(self, filename, content):
        path = self._safe(filename)
        os.makedirs(os.path.dirname(path),exist_ok=True)
        with open(path,"w",encoding="utf-8") as f: f.write(content)
        lines = content.count("\n")
        return f"✅ Written: {filename} ({len(content):,} chars, {lines} lines)"

    def _patch_file(self, filename, old_code, new_code):
        path = self._safe(filename)
        if not os.path.exists(path): return f"File not found: {filename}"
        with open(path,"r",encoding="utf-8") as f: content=f.read()
        if old_code not in content: return f"❌ Pattern not found in {filename}. Use write_file for full rewrite."
        updated = content.replace(old_code, new_code, 1)
        with open(path,"w",encoding="utf-8") as f: f.write(updated)
        return f"✅ Patched: {filename}"

    def _read_file(self, filename):
        path=self._safe(filename)
        if not os.path.exists(path): return f"Not found: {filename}"
        with open(path,"r",errors="replace") as f: c=f.read()
        return c if len(c)<15000 else c[:15000]+"\n...(truncated)"

    def _list_files(self, path="."):
        full=self._safe(path)
        if not os.path.exists(full): return "Not found"
        lines=[]
        for root,dirs,files in os.walk(full):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            level=root.replace(full,"").count(os.sep)
            lines.append("  "*level+"📁 "+os.path.basename(root)+"/")
            for file in files:
                size=os.path.getsize(os.path.join(root,file))
                lines.append("  "*(level+1)+f"📄 {file} ({size:,}b)")
        return "\n".join(lines) or "Empty"

    def _shell(self, command):
        for b in ["rm -rf /","mkfs",":(){:|:&};"]:
            if b in command: return f"Blocked: {b}"
        r=subprocess.run(command,shell=True,capture_output=True,text=True,timeout=60,cwd=WORKSPACE)
        return ((r.stdout or "")+(f"\nSTDERR:{r.stderr}" if r.stderr else "")).strip()

    def _web_search(self, query):
        try:
            h={"User-Agent":"Mozilla/5.0"}
            r=requests.get(f"https://html.duckduckgo.com/html/?q={query}",headers=h,timeout=15)
            snippets=re.findall(r'result__snippet["\s][^>]*>(.*?)</a>',r.text,re.DOTALL)
            titles  =re.findall(r'result__a["\s][^>]*>(.*?)</a>',r.text,re.DOTALL)
            out=[]
            for i in range(min(5,len(titles))):
                t=re.sub(r'<[^>]+>','',titles[i]).strip()
                s=re.sub(r'<[^>]+>','',snippets[i]).strip() if i<len(snippets) else ""
                out.append(f"{i+1}. {t}\n   {s}")
            return "\n\n".join(out) or "No results"
        except Exception as e: return f"Search error: {e}"

    def _scrape(self, url):
        try:
            r=requests.get(url,headers={"User-Agent":"Mozilla/5.0"},timeout=15)
            try:
                from bs4 import BeautifulSoup
                soup=BeautifulSoup(r.text,"html.parser")
                for t in soup(["script","style","nav","footer"]): t.decompose()
                text=soup.get_text(separator="\n",strip=True)
            except ImportError:
                text=re.sub(r'<[^>]+>','',r.text)
            lines=[l.strip() for l in text.splitlines() if l.strip()]
            result="\n".join(lines)
            return result[:5000]+"...(truncated)" if len(result)>5000 else result
        except Exception as e: return f"Scrape error: {e}"

    def _create_project(self, name, ptype):
        from tools.project_tools import ProjectTools
        return ProjectTools(WORKSPACE).scaffold(name, ptype)

    def _git_op(self, op, args):
        if op not in ["init","add","commit","status","log","diff","branch"]: return f"Not allowed: {op}"
        r=subprocess.run(f"git {op} {args}",shell=True,capture_output=True,text=True,timeout=30,cwd=WORKSPACE)
        return (r.stdout+r.stderr).strip()

    def _create_docx(self, p):
        from tools.doc_tools import create_docx
        return create_docx(p["filename"], p.get("title","Document"), p.get("sections",[]))

    def _create_pdf(self, p):
        from tools.doc_tools import create_pdf
        return create_pdf(p["filename"], p.get("title","Document"), p.get("content",""))

    def _create_excel(self, p):
        from tools.doc_tools import create_excel
        return create_excel(p["filename"], p.get("sheets",[]))

    def _create_pptx(self, p):
        from tools.doc_tools import create_pptx
        return create_pptx(p["filename"], p.get("title","Presentation"), p.get("slides",[]))

    def _read_pdf(self, filename):
        try:
            import pdfplumber
            path=self._safe(filename)
            text=""
            with pdfplumber.open(path) as pdf:
                for i,page in enumerate(pdf.pages):
                    text+=f"\n--- Page {i+1} ---\n"+(page.extract_text() or "")
            return text[:8000]
        except ImportError: return "pip install pdfplumber"
        except Exception as e: return f"PDF error: {e}"

    def _sqlite(self, db_file, sql):
        try:
            path=self._safe(db_file)
            con=sqlite3.connect(path)
            cur=con.cursor()
            cur.execute(sql)
            if sql.strip().upper().startswith("SELECT"):
                rows=cur.fetchall()
                cols=[d[0] for d in cur.description]
                con.close()
                header="|".join(cols)
                sep="|".join(["-"*len(c) for c in cols])
                data="\n".join("|".join(str(v) for v in row) for row in rows[:50])
                return f"{header}\n{sep}\n{data}\n({len(rows)} rows)"
            else:
                con.commit(); con.close()
                return f"✅ SQL executed ({cur.rowcount} rows affected)"
        except Exception as e: return f"SQLite error: {e}"
