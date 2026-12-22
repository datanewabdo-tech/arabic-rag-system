#!/bin/sh
command -v python3 || command -v python || ls /usr/local/bin | grep -i python | head -3
python3 -c 'import torch; print("torch", torch.__version__, "cuda", torch.version.cuda)' 2>/dev/null \
  || /usr/bin/python3 -c 'import torch; print("torch", torch.__version__, "cuda", torch.version.cuda)' 2>/dev/null
cat /usr/local/cuda/version.json 2>/dev/null | head -5 || true
nvcc --version 2>/dev/null | tail -2 || true
