# Soccer Analytics AI

Explore the 2022 FIFA World Cup with player, team, and match data from [StatsBomb Open Data](https://github.com/hudl/open-data). Chat uses the same tournament data.

## Run locally

For a new checkout, complete [first-time setup](#first-time-setup) below. Then open two terminals in the repository root.

**Terminal 1 · API**

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn backend.api.main:app --reload --port 8000
```

If you installed the backend in Conda, activate that environment in place of `.venv`.

**Terminal 2 · Web app**

```powershell
cd frontend
npm run dev
```

Open [the app](http://localhost:3000). Check the database connection at [API health](http://127.0.0.1:8000/api/v1/health).

## First-time setup

Install Python 3.13, Node.js 24 with npm, Git, and PostgreSQL. Run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install fastapi "uvicorn[standard]" "psycopg[binary]" langgraph langchain-openai sqlglot
npm --prefix frontend ci
```

Start PostgreSQL and create a database. If you already have a database for this project, use its connection URL and skip `createdb`.

```powershell
createdb -h 127.0.0.1 -U postgres world_cup_2022
```

Create or update `.env` in the repository root using your own credentials. Use a PostgreSQL account that can run the migrations, including creating the `analyst_readonly` role.

```dotenv
DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/world_cup_2022
OPENAI_API_KEY=YOUR_OPENAI_API_KEY
```

The OpenAI key is required for Chat. Set `OPENAI_MODEL` if you need to use a different model available to your account.

### Load the World Cup data

Run this once for an empty database. If `data/raw/world-cup-2022/manifest.json` already exists, skip the clone and extract commands.

```powershell
git clone --depth 1 https://github.com/hudl/open-data.git open-data-master
python -m data.ingestion.extract --source open-data-master/data
python -m data.ingestion.migrate
python -m data.ingestion.load_raw
python -m data.ingestion.load_core
python -m data.ingestion.build_analytics
```

Start both servers using the commands under [Run locally](#run-locally).
