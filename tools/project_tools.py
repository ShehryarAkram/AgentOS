import os

TEMPLATES = {
    "python": {
        "main.py": 'def main():\n    print("Hello, World!")\n\nif __name__ == "__main__":\n    main()\n',
        "requirements.txt": "# Add dependencies here\n",
        "README.md": "# Project\n\n## Run\n```bash\npython main.py\n```\n",
    },
    "fastapi": {
        "main.py": 'from fastapi import FastAPI\nfrom fastapi.middleware.cors import CORSMiddleware\n\napp = FastAPI()\napp.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])\n\n@app.get("/")\ndef root():\n    return {"message": "Hello World"}\n',
        "requirements.txt": "fastapi\nuvicorn[standard]\npython-dotenv\n",
        "README.md": "# FastAPI App\n\n## Run\n```bash\nuvicorn main:app --reload\n```\n",
    },
    "node": {
        "index.js": 'const express = require("express");\nconst app = express();\napp.use(express.json());\napp.get("/", (req, res) => res.json({message: "Hello World"}));\napp.listen(3000, () => console.log("Running on :3000"));\n',
        "package.json": '{\n  "name": "app",\n  "version": "1.0.0",\n  "scripts": {"start": "node index.js"},\n  "dependencies": {"express": "^4.18.2"}\n}\n',
    },
    "react": {
        "src/App.jsx": 'import { useState } from "react";\nexport default function App() {\n  return <div><h1>My App</h1></div>;\n}\n',
        "index.html": '<!DOCTYPE html>\n<html>\n<head><title>App</title></head>\n<body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body>\n</html>\n',
        "package.json": '{\n  "name": "app",\n  "scripts": {"dev": "vite", "build": "vite build"},\n  "dependencies": {"react": "^18.2.0", "react-dom": "^18.2.0"},\n  "devDependencies": {"vite": "^5.0.0", "@vitejs/plugin-react": "^4.0.0"}\n}\n',
    },
    "fullstack": {
        "backend/main.py": 'from fastapi import FastAPI\nfrom fastapi.middleware.cors import CORSMiddleware\napp = FastAPI()\napp.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])\n@app.get("/api/hello")\ndef hello():\n    return {"message": "Hello from backend"}\n',
        "backend/requirements.txt": "fastapi\nuvicorn[standard]\n",
        "frontend/src/App.jsx": 'import { useEffect, useState } from "react";\nexport default function App() {\n  const [msg, setMsg] = useState("");\n  useEffect(() => { fetch("/api/hello").then(r=>r.json()).then(d=>setMsg(d.message)); }, []);\n  return <div><h1>{msg}</h1></div>;\n}\n',
        "README.md": "# Fullstack App\n\n## Backend\n```bash\ncd backend && uvicorn main:app --reload\n```\n\n## Frontend\n```bash\ncd frontend && npm install && npm run dev\n```\n",
    },
}


class ProjectTools:
    def __init__(self, workspace="workspace"):
        self.workspace = os.path.abspath(workspace)

    def scaffold(self, name: str, ptype: str) -> str:
        template = TEMPLATES.get(ptype.lower())
        if not template:
            return f"Unknown type: {ptype}. Options: {', '.join(TEMPLATES.keys())}"
        project_path = os.path.join(self.workspace, name)
        os.makedirs(project_path, exist_ok=True)
        created = []
        for filepath, content in template.items():
            full = os.path.join(project_path, filepath)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(content)
            created.append(filepath)
        return f"✅ Created {ptype} project '{name}':\n" + "\n".join(f"  {f}" for f in created)
