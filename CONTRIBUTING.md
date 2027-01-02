# Contributing to VISOR

Thank you for your interest in contributing to VISOR. Contributions of code, documentation, testing, bug reports and research are welcome.

VISOR is an experimental video-to-3D reconstruction project. Some pipeline stages are compute-intensive and may not work on every machine. Please read the [README](README.md) and [architecture notes](docs/ARCHITECTURE.md) before making changes.

## Before you start

1. Search existing issues and pull requests to avoid duplicate work.
2. For a substantial change, open or comment on an issue first so the approach can be discussed.
3. Check the issue's level, priority and acceptance criteria.
4. Do not claim that a reconstruction stage works unless you have tested it and can describe the environment used.

## Development setup

### Frontend

Requirements: Node.js and npm.

```bash
git clone https://github.com/AnjaniBeesu/VISOR.git
cd VISOR
npm install
npm run dev
```

Run the tests and a production build before submitting frontend changes:

```bash
npm test
npm run build
```

### Backend

Requirements: Python 3, Docker with Docker Compose, and sufficient disk space. The container uses the COLMAP image and installs the Python dependencies from `backend/requirements.txt`.

```bash
docker compose up --build
```

The API is available at `http://localhost:8000`. Health check: `http://localhost:8000/api/health`.

The current dense reconstruction stage expects a CUDA-capable COLMAP build and compatible NVIDIA GPU. A CPU-only environment can be used for frontend work, API integration and some preparation tasks, but it should not be reported as having completed dense reconstruction unless the stage actually ran successfully.

## Workflow

1. Fork the repository.
2. Create a focused branch from `main`:
   ```bash
   git checkout -b type/short-description
   ```
   Examples: `docs/update-setup-guide`, `fix/upload-validation`, `feat/progress-indicator`.
3. Make a small, focused change.
4. Keep code consistent with the surrounding files and avoid unrelated refactors.
5. Run the relevant checks and record the results.
6. Commit with a clear message, for example:
   ```bash
   git commit -m "docs: clarify local setup"
   ```
7. Push your branch and open a pull request against `main`.

## Pull request expectations

A good pull request should:

- Explain the problem and the proposed solution.
- Link the related issue using `Closes #123` when applicable.
- List the files or components changed.
- Include the exact tests or commands run and their results.
- Include screenshots or a short recording for visible UI changes.
- Mention hardware, operating system and dependency details for reconstruction-related changes.
- Document known limitations and any follow-up work.
- Avoid including videos, generated point clouds, meshes, model files, secrets or other large artifacts unless the issue explicitly requires them.

## Code and documentation standards

- Prefer readable, maintainable changes over clever abstractions.
- Validate untrusted input and handle errors explicitly.
- Do not commit credentials, personal data or local environment files.
- Keep configuration in documented environment variables where appropriate.
- Update the README or architecture documentation when behaviour, setup or requirements change.
- Preserve the distinction between implemented, experimental and planned functionality.
- Do not silently substitute a sparse point cloud or illustrative preview for a completed dense reconstruction.

## Testing

Run the checks relevant to your change. At minimum, frontend changes should pass `npm test` and `npm run build`. Backend changes should pass the backend unit tests and include reproducible steps for anything the tests do not cover.

Run the frontend component tests from the project root, after `npm install`:

```bash
npm test
```

They load `index.html` in a simulated browser (jsdom). API replies, WebGL and 3D model files are replaced by stand-ins, so they need no backend, GPU or network. They do not check layout or real 3D rendering, so look at visible changes in a browser too. New tests go in `tests/frontend/`.

Run the backend unit tests with Python 3.10, 3.11 or 3.12:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest
```

FFmpeg, FFprobe, COLMAP and Open3D are replaced by stand-ins in these tests, so they need no GPU, Docker, external tools or sample videos. Passing them does not show that a reconstruction stage works.

`python -m pytest e2e` runs the API with a real video and a fake COLMAP. See [docs/END_TO_END_TESTS.md](docs/END_TO_END_TESTS.md).

For reconstruction changes, report whether you tested:
- Video validation and frame extraction.
- COLMAP feature extraction and matching.
- Sparse reconstruction.
- Dense reconstruction and stereo fusion.
- Mesh generation and GLB export.
- Loading the resulting GLB in the browser viewer.

A test that could not be run should be marked as not run, with the reason.

## Licensing

By submitting a contribution, you agree that it may be distributed under the repository's [Apache License 2.0](LICENSE), unless a separate written agreement says otherwise. Only submit work you have the right to contribute, and identify third-party code or assets and their licenses.

## Community

Be respectful, constructive and inclusive. Follow the [Code of Conduct](CODE_OF_CONDUCT.md). For security vulnerabilities, do not open a public issue; follow [SECURITY.md](SECURITY.md).

Thank you for helping make VISOR more reproducible, accessible and useful.
