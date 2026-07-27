# Run Commands

## Start all services
```bash
cd /mnt/F/projects/ocr
eval "$(conda shell.zsh hook)"
conda activate cybercrime
CUDA_VISIBLE_DEVICES="" bash run_all.sh
```

## Start individual services
```bash
cd /mnt/F/projects/ocr
eval "$(conda shell.zsh hook)"
conda activate cybercrime

# OCR (port 8001)
CUDA_VISIBLE_DEVICES="" nohup python -m uvicorn ocr.app:app --host 0.0.0.0 --port 8001 > logs/ocr.log 2>&1 &

# Classifier (port 8004)
CUDA_VISIBLE_DEVICES="" nohup python -m uvicorn classifier.app:app --host 0.0.0.0 --port 8004 > logs/classifier.log 2>&1 &

# RAG (port 8003)
CUDA_VISIBLE_DEVICES="" nohup python -m uvicorn rag.app:app --host 0.0.0.0 --port 8003 > logs/rag.log 2>&1 &

# Integrated (port 8002)
CUDA_VISIBLE_DEVICES="" nohup uvicorn integrated_service:app --host 0.0.0.0 --port 8002 > logs/integrated.log 2>&1 &
```

## Restart a single service
```bash
fuser -k <PORT>/tcp && sleep 2 && <start command>
```

## Check status
```bash
./status.sh
```

## Stop all
```bash
./stop_all.sh
```
