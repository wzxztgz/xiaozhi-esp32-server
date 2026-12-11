ARG RAGFLOW_IMAGE=infiniflow/ragflow:v0.22.0
FROM ${RAGFLOW_IMAGE}

COPY markdown_chunks.py /ragflow/rag/svr/xiaozhi_markdown_chunks.py
RUN grep -q '^    trio.run(main)$' /ragflow/rag/svr/task_executor.py \
    && sed -i '/^    trio.run(main)$/i\    from rag.svr.xiaozhi_markdown_chunks import install\n    install(FACTORY)' /ragflow/rag/svr/task_executor.py
