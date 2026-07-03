FROM python:3.10

WORKDIR /app

# Install CPU-only torch/torchvision FIRST from the CPU index so sentence-transformers
# does not pull the massive CUDA build from default PyPI.
RUN pip install --no-cache-dir \
    torch==2.2.2 torchvision==0.17.2 \
    --index-url https://download.pytorch.org/whl/cpu

# Install the remaining dependencies (torch already satisfied above).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the sentence-transformers model at build time so the running
# pipeline never needs network access to huggingface.co (per-request HEAD
# lookups previously stalled and crashed the Pathway engine).
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

# Force offline model loading at runtime — use the baked cache only.
ENV HF_HUB_OFFLINE=1
ENV TRANSFORMERS_OFFLINE=1

# Copy the application
COPY . /app/

# Create output directory for Pathway streaming results
RUN mkdir -p /app/output

# Run the Pathway streaming pipeline directly.
CMD ["python", "pipeline.py"]
