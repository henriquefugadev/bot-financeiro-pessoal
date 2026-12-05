"""RAG dos produtos: embeddings (Gemini) guardados no Postgres com pgvector.

- `vector.py`     tipo de coluna `vector(N)` do pgvector para o SQLAlchemy
- `embeddings.py` quem transforma texto em vetor (Gemini; um falso nos testes)
- `index.py`      indexação (escrita) e busca por similaridade (leitura)
"""
