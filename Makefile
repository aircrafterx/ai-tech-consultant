.PHONY: setup start test demo

ifeq ($(OS),Windows_NT)
	PY := task1-knowledge-brain/.venv/Scripts/python.exe
	PIP := task1-knowledge-brain/.venv/Scripts/pip.exe
	UVICORN := task1-knowledge-brain/.venv/Scripts/uvicorn.exe
else
	PY := task1-knowledge-brain/.venv/bin/python
	PIP := task1-knowledge-brain/.venv/bin/pip
	UVICORN := task1-knowledge-brain/.venv/bin/uvicorn
endif

setup:
ifeq ($(OS),Windows_NT)
	@if not exist "task1-knowledge-brain\.venv\Scripts\python.exe" python -m venv task1-knowledge-brain/.venv
else
	@test -x "$(PY)" || python3 -m venv task1-knowledge-brain/.venv
endif
	"$(PIP)" install -r task1-knowledge-brain/requirements.txt
	cd task2-inbox-agent && npm install

start:
	npm start

test:
	npm test

demo:
ifeq ($(OS),Windows_NT)
	powershell -ExecutionPolicy Bypass -File ./demo.ps1
else
	@echo "Run ./demo.ps1 on Windows, or verify http://localhost:8000/health and http://localhost:3001/health with curl."
endif
