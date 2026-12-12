FROM vllm/vllm-openai:v0.34.0
RUN printf '%s\n' \
  '#!/usr/bin/python3' \
  'import sys' \
  'from vllm.entrypoints.cli.main import main' \
  'if __name__ == "__main__":' \
  '    sys.exit(main())' \
  > /usr/local/bin/vllm \
 && chmod 755 /usr/local/bin/vllm
