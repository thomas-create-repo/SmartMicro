# CI

GitHub Actions workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)。

## 触发

- push 到 `main`
- 任意 pull request
- 手动 `workflow_dispatch`

## Backend job

```sh
npm ci --ignore-scripts
uv sync --locked
npm run contracts && git diff --exit-code -- contracts
uv run ruff check backend tests scripts deploy/video-worker/app
uv run ruff format --check backend tests scripts deploy/video-worker/app
uv run python scripts/check_size.py --check
docker compose --env-file deploy/.env.example -f deploy/compose.yml config > /dev/null
uv run python -m unittest discover -s tests
```

`unittest` 同时覆盖架构边界测试、课程/课堂合同测试和 TTS/Skill 运行时测试。`test_sdk_runtime` 会启动 Node 子进程，所以 backend job 也需要安装 npm 依赖。

## Frontend job

```sh
npm ci --ignore-scripts
npm run format:check
npm run build
node --test tests/*.mjs
```

## 本地等价命令

```sh
npm ci --ignore-scripts
uv sync --locked
npm run contracts
npm run lint:py
npm run format:check
npm run build
npm run test:node
uv run python -m unittest discover -s tests
npm run check:size:strict
```

CI 不读取 `.env`，也不访问真实模型、图片或 TTS 服务；测试使用临时目录和 mock provider。