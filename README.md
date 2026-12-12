# AgentOS v4

AgentOS is a local Flask and Ollama agent interface for chat and resumable code-generation pipelines. It can use one local Ollama model as a fallback for every role or use multiple models when they are installed.

## Requirements

- Python 3.10 or newer
- Ollama
- Git
- Optional: Anthropic or OpenAI API key
- Optional for generated Node projects: Node.js 18 or newer

## Linux Setup

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd agentosv4

python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
ollama serve
```

Open a second terminal, then pull at least one model:

```bash
ollama pull huihui_ai/qwen3-abliterated:8b-v2
ollama list
./run.sh
```

## Windows Setup

```powershell
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd agentosv4

python -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt

Copy-Item .env.example .env
ollama serve
```

Open a second terminal:

```powershell
ollama pull huihui_ai/qwen3-abliterated:8b-v2
ollama list
run.bat
```

## macOS Setup

Ollama provides a macOS application and also exposes the `ollama` command. Then use the Linux commands:

```bash
ollama pull huihui_ai/qwen3-abliterated:8b-v2
ollama list
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
./run.sh
```

## Configuration

The default Ollama address is `http://localhost:11434`. Set `OLLAMA_URL` in `.env` if Ollama uses another address.

Optional cloud API variables:

```text
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
```

Leave them empty to use Ollama only.

## Running

Start AgentOS with:

```bash
./run.sh
```

Or run the Flask development server directly:

```bash
source venv/bin/activate
python app.py
```

Open `http://localhost:5000`.

For Gunicorn without the setup script:

```bash
source venv/bin/activate
gunicorn app:app --bind 0.0.0.0:5000 --timeout 0 --workers 1 --threads 4
```

## Model Behavior

AgentOS is configured with preferred models for router, planning, coding, research, and review roles. If a preferred model is not installed, it automatically uses any available local model as a fallback.

A single model is enough to run the interface. Additional optional models can be installed with:

```bash
ollama pull qwen2.5:1.5b
ollama pull qwen2.5-coder:3b
ollama pull qwen2.5:3b
ollama pull deepseek-r1:1.5b
```

## Generated Files

The `workspace/` directory stores projects and files created by the agent. Local virtual environments, chat history, environment variables, caches, and Node dependencies are excluded by `.gitignore`.

Generated Node projects may require their own dependencies:

```bash
cd workspace/<project-folder>
npm install
npm start
```

## Troubleshooting

Check Ollama:

```bash
ollama list
curl http://localhost:11434/api/tags
```

Check AgentOS APIs:

```bash
curl http://localhost:5000/api/models
curl http://localhost:5000/api/roles
```

If port `5000` is busy, stop the existing process or change the port in `app.py` and `run.sh`.

If no model is found, start Ollama and pull a model:

```bash
ollama serve
ollama pull huihui_ai/qwen3-abliterated:8b-v2
```
