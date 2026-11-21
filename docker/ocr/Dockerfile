# Endpoint OCR (ADR-2, README 5.2): vLLM z LightOnOCR, API zgodne z OpenAI pod /v1.
# Obraz przygotowuje WP1. Wdrożenie (usługodawca i serwer w UE/EOG, klucz, limity) to WP11.
#
#   docker build -t odwolania2json-ocr docker/ocr
#   docker run --gpus all -p 8000:8000 -e VLLM_API_KEY=<klucz> \
#     -v hf-cache:/root/.cache/huggingface odwolania2json-ocr
#
# Model i rewizja muszą być zgodne z config/app.yaml (ocr.model, ocr.revision).
# Wspólne GPU z innym modelem (np. Basal na 12 GB): OCR_GPU_MEMORY_UTILIZATION=0.25.
# Treści zapytań nie logujemy (skany zawierają dane osobowe): nie dodawać --enable-log-requests.
FROM vllm/vllm-openai:v0.33.0

ENV OCR_MODEL=lightonai/LightOnOCR-2-1B \
    OCR_REVISION=be7c41313c30e940fe5571de59e5fabc779e00c8 \
    OCR_MAX_MODEL_LEN=8192 \
    OCR_GPU_MEMORY_UTILIZATION=0.90 \
    OCR_MAX_NUM_SEQS=8

EXPOSE 8000

# Flagi --limit-mm-per-prompt, --mm-processor-cache-gb i --no-enable-prefix-caching jak w karcie modelu.
ENTRYPOINT ["/bin/sh", "-c", "exec vllm serve \"$OCR_MODEL\" --revision \"$OCR_REVISION\" --host 0.0.0.0 --port 8000 --limit-mm-per-prompt '{\"image\": 1}' --mm-processor-cache-gb 0 --no-enable-prefix-caching --max-model-len \"$OCR_MAX_MODEL_LEN\" --gpu-memory-utilization \"$OCR_GPU_MEMORY_UTILIZATION\" --max-num-seqs \"$OCR_MAX_NUM_SEQS\" \"$@\"", "--"]
